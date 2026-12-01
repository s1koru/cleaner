from datetime import date
from time import time
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from backend.app.api.auth import current, error, mutation
from backend.app.api.cleaning import command
from backend.app.services.cleaning import (
    finish_session, home_date, interval_open, one, open_session, skipped_day, today_view, transaction, write,
)
from backend.app.services.competition import competition_view, participants, running_joint, week_start, week_view

router = APIRouter()


class Review(BaseModel):
    rating: int = Field(ge=1, le=5, strict=True)
    comment: str = Field(default='', max_length=300)


class JoinJoint(BaseModel):
    attach_current: bool = False


class FinishJoint(BaseModel):
    confirmed: bool


@router.get('/competition')
def competition(member=Depends(current)):
    with transaction() as conn:
        return competition_view(conn, member)


@router.get('/weeks')
def week(start: date | None = None, member=Depends(current)):
    now = int(time())
    today = home_date(member, now)
    monday = week_start(start or today)
    if monday > week_start(today):
        error(422, 'future_week', 'Эта неделя еще не началась.')
    with transaction() as conn:
        return week_view(conn, member, monday, today, now)


@router.post('/sessions/{session_id}/review')
def review(session_id: str, body: Review, request: Request,
           key: str = Header(min_length=8, max_length=80, alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        session = one(conn, """SELECT s.* FROM cleaning_session s JOIN member m ON m.id=s.member_id
            WHERE s.id=:id AND m.household_id=:home""", id=session_id, home=member['household_id'])
        if not session:
            error(404, 'session_missing', 'Сеанс не найден.')
        if session['member_id'] == member['id']:
            error(403, 'self_review', 'Свою уборку оценивает партнер.')
        if session['status'] != 'finished' or not one(conn, """SELECT 1 FROM task_instance t
                JOIN points_entry p ON p.task_id=t.id WHERE t.session_id=:id LIMIT 1""", id=session_id):
            error(409, 'review_unavailable', 'Оценка доступна после завершения уборки с выполненными делами.')
        if one(conn, 'SELECT 1 FROM session_review WHERE session_id=:id', id=session_id):
            error(409, 'already_reviewed', 'Эта уборка уже оценена.')
        owner, day = session['member_id'], home_date(member, session['finished_at']).isoformat()
        previous = one(conn, 'SELECT points FROM daily_bonus WHERE member_id=:id AND day=:day', id=owner, day=day)
        delta = max(0, body.rating - (previous['points'] if previous else 0))
        write(conn, """INSERT INTO session_review(session_id,reviewer_id,rating,comment,bonus_delta)
            VALUES(:session,:reviewer,:rating,:comment,:delta)""",
              session=session_id, reviewer=member['id'], rating=body.rating, comment=body.comment.strip(), delta=delta)
        if delta:
            write(conn, """INSERT INTO daily_bonus(member_id,day,points) VALUES(:id,:day,:points)
                ON CONFLICT(member_id,day) DO UPDATE SET points=excluded.points""", id=owner, day=day, points=body.rating)
        return today_view(conn, member)

    return command(request, member, body, key, apply)


def enter_joint(conn, member, joint_id, now, attach_current):
    owner = member['id']
    if skipped_day(conn, owner, home_date(member, now).isoformat()):
        error(409, 'paid_skip', 'На сегодня уже оформлен пропуск.')
    session = open_session(conn, owner)
    active = None
    status = 'active'
    if session:
        if not attach_current:
            error(409, 'confirm_attach', 'Подтверди переход из личной уборки.')
        active = one(conn, "SELECT id FROM task_instance WHERE session_id=:id AND status='active'", id=session['id'])
        if active:
            status = session['status']
        finish_session(conn, session['id'], now)
    session_id = str(uuid4())
    write(conn, """INSERT INTO cleaning_session(id,member_id,status,started_at,last_event_at)
        VALUES(:id,:owner,:status,:now,:now)""", id=session_id, owner=owner, status=status, now=now)
    write(conn, """INSERT INTO joint_participant(joint_id,member_id,session_id)
        VALUES(:joint,:owner,:session)""", joint=joint_id, owner=owner, session=session_id)
    if active:
        write(conn, "UPDATE task_instance SET status='active',session_id=:session WHERE id=:id",
              session=session_id, id=active['id'])
        if status == 'active':
            interval_open(conn, session_id, active['id'], now)


@router.post('/joint-sessions')
def start_joint(body: JoinJoint, request: Request,
                key: str = Header(min_length=8, max_length=80, alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        home = member['household_id']
        if not one(conn, 'SELECT 1 FROM member WHERE household_id=:home AND id<>:id', home=home, id=member['id']):
            error(409, 'partner_missing', 'Для совместной уборки нужен второй участник.')
        if running_joint(conn, home):
            error(409, 'joint_exists', 'Совместная уборка уже началась.')
        now, joint_id = int(time()), str(uuid4())
        write(conn, 'INSERT INTO joint_session(id,household_id,started_at) VALUES(:id,:home,:now)',
              id=joint_id, home=home, now=now)
        enter_joint(conn, member, joint_id, now, body.attach_current)
        return today_view(conn, member)

    return command(request, member, body, key, apply)


@router.post('/joint-sessions/{joint_id}/join')
def join_joint(joint_id: str, body: JoinJoint, request: Request,
               key: str = Header(min_length=8, max_length=80, alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        joint = running_joint(conn, member['household_id'])
        if not joint or joint['id'] != joint_id:
            error(409, 'joint_closed', 'Совместная уборка уже завершилась.')
        if any(person['member_id'] == member['id'] for person in participants(conn, joint_id)):
            error(409, 'joint_joined', 'Ты уже участвовал в этой уборке.')
        enter_joint(conn, member, joint_id, int(time()), body.attach_current)
        return today_view(conn, member)

    return command(request, member, body, key, apply)


@router.post('/joint-sessions/{joint_id}/finish')
def finish_joint(joint_id: str, body: FinishJoint, request: Request,
                 key: str = Header(min_length=8, max_length=80, alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        joint = running_joint(conn, member['household_id'])
        if not joint or joint['id'] != joint_id:
            error(409, 'joint_closed', 'Совместная уборка уже завершилась.')
        people = participants(conn, joint_id)
        if not any(person['member_id'] == member['id'] for person in people):
            error(403, 'joint_not_joined', 'Закрыть уборку может ее участник.')
        if not body.confirmed:
            error(422, 'joint_confirmation', 'Подтверди завершение уборки для дома.')
        now = max(int(time()), *(person['last_event_at'] for person in people))
        for person in people:
            if person['status'] != 'finished':
                finish_session(conn, person['session_id'], now)
        write(conn, 'UPDATE joint_session SET finished_at=:now WHERE id=:id', id=joint_id, now=now)
        return today_view(conn, member)

    return command(request, member, body, key, apply)
