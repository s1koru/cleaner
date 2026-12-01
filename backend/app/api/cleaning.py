import json
from datetime import date
from hashlib import sha256
from time import time
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field

from backend.app.api.auth import current, error, mutation
from backend.app.services.cleaning import (
    ORDERED_TASKS, SKIP_DAY_COST, TASK_FIELDS, TRANSFER_COST, add_task, all_rows, finish_session, home_date, interval_close,
    interval_open, one, open_session, points_balance, session_view, skipped_day, today_view,
    transaction, write,
)

router = APIRouter()


class TaskChange(BaseModel):
    expected_version: int = Field(ge=1)
    checked: list[int] | None = Field(default=None, max_length=30)
    occurred_at: int | None = Field(default=None, gt=0)


class SessionChange(BaseModel):
    expected_version: int = Field(ge=1)
    occurred_at: int | None = Field(default=None, gt=0)


class DaySkip(BaseModel):
    expected_date: date


def spend(conn, owner, day, kind, points, task_id=None):
    if points_balance(conn, owner) < points:
        error(409, 'insufficient_points', 'Не хватает баллов.')
    write(conn, """INSERT INTO point_spend(id,member_id,kind,points,day,task_id)
        VALUES (:id,:owner,:kind,:points,:day,:task)""",
          id=str(uuid4()), owner=owner, kind=kind, points=points, day=day, task=task_id)


def command(request, member, body, key, apply):
    payload = body.model_dump(mode='json')
    if payload.get('occurred_at') is None:
        payload.pop('occurred_at', None)
    payload = json.dumps(payload, sort_keys=True)
    fingerprint = sha256(f'{request.method} {request.url.path}\n{payload}'.encode()).hexdigest()
    owner = member['id']
    with transaction() as conn:
        previous = one(conn, 'SELECT * FROM command_receipt WHERE member_id=:id AND key=:key',
                       id=owner, key=key)
        if previous:
            if previous['fingerprint'] != fingerprint:
                error(409, 'command_conflict', 'Эта команда уже использована для другого действия.')
            return json.loads(previous['response'])
        result = apply(conn)
        write(conn, """INSERT INTO command_receipt(member_id,key,fingerprint,response)
            VALUES(:id,:key,:fingerprint,:response)""", id=owner, key=key, fingerprint=fingerprint,
              response=json.dumps(result, ensure_ascii=False))
        return result


def check_version(entity, expected):
    if entity['version'] != expected:
        error(409, 'outdated', 'Данные изменились. План обновлен, повтори действие.')


def event_time(session, occurred_at, now):
    if occurred_at is None:
        return now
    if occurred_at > now + 60:
        error(422, 'future_event', 'Проверь время на устройстве. Действие датировано будущим.')
    if occurred_at < session['last_event_at']:
        error(409, 'event_order', 'Действие произошло раньше последнего изменения сеанса.')
    return min(occurred_at, now)


@router.get('/today')
def today(member=Depends(current)):
    with transaction() as conn:
        return today_view(conn, member)


@router.get('/templates')
def templates(member=Depends(current)):
    with transaction() as conn:
        today_view(conn, member)
        rows = all_rows(conn, """SELECT p.*, z.name AS zone, z.code AS zone_code
            FROM task_template p JOIN zone z ON z.id=p.zone_id ORDER BY z.position, p.rowid""")
        return [dict(row) | {'steps': json.loads(row['steps'])} for row in rows if row['cadence'] != 'retired']


@router.post('/today/skip')
def skip_today(body: DaySkip, request: Request,
               key: str = Header(min_length=8, max_length=80, alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        owner, day = member['id'], home_date(member).isoformat()
        if body.expected_date.isoformat() != day:
            error(409, 'outdated', 'Дата изменилась. Открой актуальный план.')
        if skipped_day(conn, owner, day):
            error(409, 'already_skipped', 'Сегодня уже оформлен пропуск.')
        if open_session(conn, owner) or one(conn, """SELECT 1 FROM points_entry
             WHERE member_id=:owner AND earned_date=:day LIMIT 1""", owner=owner, day=day):
            error(409, 'skip_unavailable', 'Пропуск доступен до начала уборки.')
        spend(conn, owner, day, 'skip_day', SKIP_DAY_COST)
        return today_view(conn, member)

    return command(request, member, body, key, apply)


class Special(BaseModel):
    day: date


@router.post('/special')
def special(body: Special, request: Request,
            key: str = Header(min_length=8,max_length=80,alias='Idempotency-Key'), member=Depends(mutation)):
    def apply(conn):
        plan = today_view(conn,member)
        if plan['date'] != body.day.isoformat() or not plan['can_special']:
            error(409,'special_unavailable','Особое поручение сейчас недоступно.')
        template=one(conn,"SELECT * FROM task_template WHERE code='pantry'")
        add_task(conn,member['household_id'],plan['date'],template,member['id'])
        return today_view(conn,member)
    return command(request,member,body,key,apply)


@router.post('/tasks/{task_id}/{action}')
def change_task(task_id: str, action: str, body: TaskChange, request: Request,
                key: str = Header(min_length=8, max_length=80, alias='Idempotency-Key'),
                member=Depends(mutation)):
    owner, home = member['id'], member['household_id']

    def apply(conn):
        task = one(conn, TASK_FIELDS + ' WHERE t.id=:id AND t.household_id=:home', id=task_id, home=home)
        if not task:
            error(404, 'task_missing', 'Дело не найдено.')
        if task['member_id'] not in (None, owner):
            error(403, 'other_owner', 'Это дело партнера.')
        check_version(task, body.expected_version)
        now = int(time())
        day = home_date(member, now).isoformat()
        session = open_session(conn, owner)
        if action in ('start', 'skip-clean', 'transfer') and skipped_day(conn, owner, day):
            error(409, 'paid_skip', 'На сегодня уже оформлен пропуск.')
        if action == 'transfer':
            if (body.occurred_at is not None or task['status'] != 'planned' or task['plan_date'] != day
                    or task['member_id'] != owner or task['cadence'] == 'retired'
                    or one(conn, 'SELECT 1 FROM time_interval WHERE task_id=:id LIMIT 1', id=task_id)):
                error(409, 'transfer_unavailable', 'Передать можно свое неначатое дело из сегодняшнего плана.')
            partner = one(conn, 'SELECT id FROM member WHERE household_id=:home AND id<>:owner',
                          home=home, owner=owner)
            if not partner or skipped_day(conn, partner['id'], day):
                error(409, 'partner_unavailable', 'Партнер сегодня не может принять дело.')
            spend(conn, owner, day, 'transfer', TRANSFER_COST, task_id)
            write(conn, 'UPDATE task_instance SET member_id=:partner, version=version+1 WHERE id=:id',
                  partner=partner['id'], id=task_id)
        elif action == 'start':
            if body.occurred_at is not None:
                error(422, 'online_only', 'Для начала дела нужно подключение.')
            if task['status'] != 'planned' or task['plan_date'] != day or task['cadence'] == 'retired':
                error(409, 'task_unavailable', 'Это дело сейчас недоступно.')
            if session and (session['status'] == 'paused' or one(conn, """SELECT 1 FROM task_instance
                    WHERE session_id=:id AND status='active'""", id=session['id'])):
                error(409, 'active_task', 'Сначала закончи текущее дело или заверши сеанс.')
            session_id = session['id'] if session else str(uuid4())
            if not session:
                write(conn, """INSERT INTO cleaning_session(id, member_id, status, started_at, last_event_at)
                    VALUES (:id,:owner,'active',:now,:now)""", id=session_id, owner=owner, now=now)
            else:
                write(conn, 'UPDATE cleaning_session SET last_event_at=:now, version=version+1 WHERE id=:id',
                      id=session_id, now=now)
            write(conn, """UPDATE task_instance SET member_id=:owner, session_id=:session,
                status='active', version=version+1 WHERE id=:id""",
                  owner=owner, session=session_id, id=task_id)
            if task['template_code'] == 'laundry' and json.loads(task['checked']) == [0, 1]:
                write(conn, "UPDATE cleaning_session SET status='paused' WHERE id=:id", id=session_id)
            else:
                interval_open(conn, session_id, task_id, now)
        elif action == 'skip-clean' and task['status'] in ('planned', 'active'):
            if body.occurred_at is not None:
                error(422, 'online_only', 'Для отметки "Уже чисто" нужно подключение.')
            if task['status'] == 'planned' and task['plan_date'] != home_date(member, now).isoformat():
                error(409, 'task_unavailable', 'Это дело сейчас недоступно.')
            if task['status'] == 'active':
                interval_close(conn, task['session_id'], now)
                write(conn, 'UPDATE time_interval SET discarded=1 WHERE task_id=:id', id=task_id)
                write(conn, """UPDATE cleaning_session SET status='active', last_event_at=:now,
                    version=version+1 WHERE id=:id""", id=task['session_id'], now=now)
            write(conn, """UPDATE task_instance SET status='already_clean', member_id=:owner,
                closed_date=:day, version=version+1 WHERE id=:id""",
                  id=task_id, day=home_date(member, now).isoformat(), owner=owner)
        elif action in ('steps', 'complete'):
            if not session or task['status'] != 'active' or task['session_id'] != session['id']:
                error(409, 'task_inactive', 'Сначала открой дело в своем сеансе.')
            now = event_time(session, body.occurred_at, now)
            steps = json.loads(task['steps'])
            previous = json.loads(task['checked'])
            checked = sorted(set(body.checked)) if body.checked is not None else previous
            if any(index < 0 or index >= len(steps) for index in checked):
                error(422, 'unknown_step', 'Один из шагов не найден.')
            if task['template_code'] in ORDERED_TASKS and (checked != list(range(len(checked)))
                    or len(set(checked) - set(previous)) > (0 if action == 'complete' else 1)):
                error(409, 'step_order', 'Отмечай шаги по порядку.')
            laundry = task['template_code'] == 'laundry' and len(steps) == 3
            if laundry and 2 in checked and 2 not in previous and session['status'] == 'paused':
                error(409, 'laundry_waiting', 'Сначала подтверди, что стирка закончилась.')
            if action == 'complete':
                if len(checked) != len(steps):
                    error(409, 'steps_incomplete', 'Сначала отметь все шаги.')
                interval_close(conn, session['id'], now)
                day = home_date(member, now).isoformat()
                write(conn, """UPDATE task_instance SET status='completed', closed_date=:day,
                    checked=:checked, version=version+1 WHERE id=:id""",
                      id=task_id, day=day, checked=json.dumps(checked))
                write(conn, """INSERT INTO points_entry(task_id, member_id, points, earned_date)
                    VALUES(:id,:owner,:points,:day)""", id=task_id, owner=owner, points=task['minutes'], day=day)
                chapters = [code for code, match in (
                    ('window', task['zone'] == 'Кухня'), ('sofa', task['template_code'] == 'tidy'),
                    ('pantry', task['template_code'] == 'pantry')) if match]
                for code in chapters:
                    write(conn, """INSERT INTO home_chapter VALUES(:home,:code,:owner) ON CONFLICT DO NOTHING""",
                          home=home, code=code, owner=owner)
                write(conn, """UPDATE cleaning_session SET status='active', last_event_at=:now,
                    version=version+1 WHERE id=:id""", id=session['id'], now=now)
            else:
                write(conn, 'UPDATE task_instance SET checked=:checked, version=version+1 WHERE id=:id',
                      id=task_id, checked=json.dumps(checked))
                if laundry and 1 in checked and 1 not in previous:
                    interval_close(conn, session['id'], now)
                    write(conn, """UPDATE cleaning_session SET status='paused', last_event_at=:now,
                        version=version+1 WHERE id=:id""", id=session['id'], now=now)
                else:
                    write(conn, 'UPDATE cleaning_session SET last_event_at=:now WHERE id=:id',
                          id=session['id'], now=now)
        else:
            error(409, 'task_action_unavailable', 'Это действие сейчас недоступно.')
        return today_view(conn, member)

    return command(request, member, body, key, apply)


@router.post('/sessions/{session_id}/{action}')
def change_session(session_id: str, action: str, body: SessionChange, request: Request,
                   key: str = Header(min_length=8, max_length=80, alias='Idempotency-Key'),
                   member=Depends(mutation)):
    owner = member['id']

    def apply(conn):
        session = one(conn, 'SELECT * FROM cleaning_session WHERE id=:id AND member_id=:owner',
                      id=session_id, owner=owner)
        if not session:
            error(404, 'session_missing', 'Сеанс не найден.')
        check_version(session, body.expected_version)
        now = event_time(session, body.occurred_at, int(time()))
        active = one(conn, "SELECT id FROM task_instance WHERE session_id=:id AND status='active'", id=session_id)
        result = None
        if action == 'pause' and session['status'] == 'active' and active:
            interval_close(conn, session_id, now)
            status = 'paused'
        elif action == 'resume' and session['status'] == 'paused' and active:
            interval_open(conn, session_id, active['id'], now)
            status = 'active'
        elif action == 'finish' and session['status'] != 'finished':
            finish_session(conn, session_id, now)
            result = session_view(conn, one(conn, 'SELECT * FROM cleaning_session WHERE id=:id', id=session_id))
            return today_view(conn, member) | {'result': result}
        else:
            error(409, 'session_action_unavailable', 'Состояние сеанса уже изменилось.')
        write(conn, """UPDATE cleaning_session SET status=:status, finished_at=:finished,
            last_event_at=:now, version=version+1 WHERE id=:id""", now=now,
              id=session_id, status=status, finished=now if status == 'finished' else None)
        return today_view(conn, member) | {'result': result}

    return command(request, member, body, key, apply)

