from datetime import datetime, timezone
from secrets import compare_digest, token_urlsafe
from time import time
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text

from backend.app.config import IOS_ORIGIN, PUBLIC_ORIGIN, SECURE_COOKIE, SESSION_COOKIE
from backend.app.db import engine
from backend.app.services.households import digest, issue_invite

router = APIRouter()
hasher = PasswordHasher()
dummy_hash = hasher.hash(token_urlsafe(32))
session_ttl = 30 * 24 * 60 * 60

PROFILE_FIELDS = 'm.id, m.slot, m.display_name, m.household_id, h.name AS home_name, h.timezone'
PROFILE_FROM = 'FROM member m JOIN household h ON h.id=m.household_id'
PROFILE = f'SELECT {PROFILE_FIELDS} {PROFILE_FROM}'


class Credentials(BaseModel):
    login: str = Field(min_length=3, max_length=64, pattern=r'^[\w.\-]+$')
    password: str = Field(min_length=10, max_length=128)

    @field_validator('login', mode='before')
    @classmethod
    def normalize_login(cls, value):
        return value.strip().casefold() if isinstance(value, str) else value


class Join(Credentials):
    code: str = Field(min_length=32, max_length=32, pattern=r'^[A-Za-z0-9_-]+$')
    display_name: str = Field(min_length=1, max_length=48)

    @field_validator('code', 'display_name', mode='before')
    @classmethod
    def trim(cls, value):
        return value.strip() if isinstance(value, str) else value


def error(status, code, message):
    raise HTTPException(status, detail={'code': code, 'message': message})


def require_origin(request: Request):
    if request.headers.get('origin') != PUBLIC_ORIGIN and not is_ios(request):
        error(403, 'origin', 'Запрос пришел с другого адреса.')


def is_ios(request: Request):
    return IOS_ORIGIN is not None and request.headers.get('origin') == IOS_ORIGIN


def session_token(request: Request):
    if is_ios(request):
        scheme, _, value = request.headers.get('authorization', '').partition(' ')
        return value if scheme.lower() == 'bearer' else None
    return request.cookies.get(SESSION_COOKIE)


def check_rate(request: Request):
    window = int(time()) // 900
    bucket = digest(request.client.host if request.client else 'unknown')
    with engine.begin() as conn:
        count = conn.execute(text("""INSERT INTO auth_attempt(bucket, window, count)
            VALUES (:bucket, :window, 1)
            ON CONFLICT(bucket, window) DO UPDATE SET count=count+1 RETURNING count"""),
                             {'bucket': bucket, 'window': window}).scalar_one()
        conn.execute(text('DELETE FROM auth_attempt WHERE window<:window'), {'window': window - 1})
    if count > 20:
        error(429, 'rate', 'Слишком много попыток входа. Попробуй через 15 минут.')


def current(request: Request):
    token = session_token(request)
    if token and len(token) == 43:
        with engine.connect() as conn:
            member = conn.execute(text(f"""SELECT {PROFILE_FIELDS}, s.csrf_token {PROFILE_FROM}
                JOIN auth_session s ON s.member_id=m.id
                WHERE s.token_hash=:token AND s.expires_at>:now"""),
                                  {'token': digest(token), 'now': int(time())}).mappings().first()
            if member:
                return dict(member)
    error(401, 'login_required', 'Войди в дом.')


def mutation(request: Request, member=Depends(current)):
    require_origin(request)
    value = request.headers.get('x-csrf-token', '')
    if not compare_digest(value.encode(), member['csrf_token'].encode()):
        error(403, 'csrf', 'Обнови страницу и повтори действие.')
    return member


def profile(conn, member):
    partner = conn.execute(text("""SELECT display_name FROM member
        WHERE household_id=:home AND id<>:id"""),
                           {'home': member['household_id'], 'id': member['id']}).scalar()
    return dict(member) | {'partner_name': partner}


def create_session(conn, request, response, member_id):
    token = token_urlsafe(32)
    csrf = token_urlsafe(32)
    now = int(time())
    old_token = session_token(request)
    conn.execute(text('DELETE FROM auth_session WHERE expires_at<=:now OR token_hash=:old'),
                 {'now': now, 'old': digest(old_token) if old_token else ''})
    conn.execute(text("""INSERT INTO auth_session(token_hash, member_id, csrf_token, expires_at)
        VALUES (:token, :member, :csrf, :expires)"""),
                 {'token': digest(token), 'member': member_id, 'csrf': csrf, 'expires': now + session_ttl})
    member = conn.execute(text(PROFILE + ' WHERE m.id=:id'), {'id': member_id}).mappings().one()
    result = profile(conn, dict(member) | {'csrf_token': csrf})
    if is_ios(request):
        return result | {'access_token': token}
    response.set_cookie(SESSION_COOKIE, token, max_age=session_ttl, secure=SECURE_COOKIE,
                        httponly=True, samesite='lax')
    return result


@router.post('/join', status_code=201)
def join(body: Join, request: Request, response: Response):
    require_origin(request)
    check_rate(request)
    code = digest(body.code)
    password_hash = hasher.hash(body.password)
    member_id = str(uuid4())
    with engine.begin() as conn:
        conn.exec_driver_sql('BEGIN IMMEDIATE')
        now = int(time())
        invite = conn.execute(text('SELECT * FROM invite WHERE token_hash=:hash'),
                              {'hash': code}).mappings().first()
        if not invite or invite['used_at'] is not None or invite['expires_at'] <= now:
            error(409, 'invite_inactive', 'Код истек или уже использован. Попроси новый код.')
        if conn.execute(text('SELECT 1 FROM member WHERE login=:login'), {'login': body.login}).scalar():
            error(409, 'login_taken', 'Этот логин уже занят.')
        params = dict(invite) | {'now': now, 'id': member_id, 'login': body.login,
                                 'name': body.display_name, 'password': password_hash}
        if conn.execute(text('SELECT 1 FROM member WHERE household_id=:household_id AND slot=:slot'),
                        params).scalar():
            error(409, 'slot_taken', 'Оба места в доме уже заняты.')
        conn.execute(text("""INSERT INTO member(id, household_id, slot, login, display_name, password_hash)
            VALUES (:id, :household_id, :slot, :login, :name, :password)"""), params)
        conn.execute(text('UPDATE invite SET used_at=:now WHERE token_hash=:token_hash'), params)
        return create_session(conn, request, response, member_id)


@router.post('/login')
def login(body: Credentials, request: Request, response: Response):
    require_origin(request)
    check_rate(request)
    with engine.connect() as conn:
        member = conn.execute(text('SELECT id, password_hash FROM member WHERE login=:login'),
                              {'login': body.login}).mappings().first()
    try:
        hasher.verify(member['password_hash'] if member else dummy_hash, body.password)
    except VerifyMismatchError:
        error(401, 'credentials', 'Проверь логин и пароль.')
    if not member:
        error(401, 'credentials', 'Проверь логин и пароль.')
    with engine.begin() as conn:
        return create_session(conn, request, response, member['id'])


@router.post('/logout', status_code=204)
def logout(request: Request, response: Response, member=Depends(mutation)):
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM auth_session WHERE token_hash=:token'),
                     {'token': digest(session_token(request))})
    response.delete_cookie(SESSION_COOKIE, secure=SECURE_COOKIE, httponly=True, samesite='lax')


@router.get('/me')
def me(member=Depends(current)):
    with engine.connect() as conn:
        return profile(conn, member)


@router.post('/invites', status_code=201)
def invite_partner(member=Depends(mutation)):
    if member['slot'] != 1:
        error(403, 'invite_forbidden', 'Приглашение создает первый участник.')
    with engine.begin() as conn:
        conn.exec_driver_sql('BEGIN IMMEDIATE')
        if conn.execute(text('SELECT 1 FROM member WHERE household_id=:id AND slot=2'),
                        {'id': member['household_id']}).scalar():
            error(409, 'slot_taken', 'Второй участник уже в доме.')
        code, expires_at = issue_invite(conn, member['household_id'], 2)
    return {'code': code, 'expires_at': datetime.fromtimestamp(expires_at, timezone.utc)}


@router.get('/zones')
def zones(member=Depends(current)):
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(text(
            'SELECT id, code, name FROM zone ORDER BY position')).mappings()]

