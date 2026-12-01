import json
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from time import time
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import text

from backend.app.db import engine
from backend.app.services.catalog import DAILY, seed_templates

TASK_FIELDS = """SELECT t.*, z.name AS zone, m.display_name AS assignee,
                         p.prerequisite, p.cadence
    FROM task_instance t JOIN task_template p ON p.code=t.template_code
    JOIN zone z ON z.id=p.zone_id LEFT JOIN member m ON m.id=t.member_id"""
TRANSFER_COST = 50
SKIP_DAY_COST = 30
ORDERED_TASKS = {'kitchen-floor', 'hall-floor', 'bath-floor', 'room-floor', 'laundry'}


def one(conn, sql, **params):
    return conn.execute(text(sql), params).mappings().first()


def all_rows(conn, sql, **params):
    return conn.execute(text(sql), params).mappings().all()


def write(conn, sql, **params):
    conn.execute(text(sql), params)


@contextmanager
def transaction():
    with engine.begin() as conn:
        conn.exec_driver_sql('BEGIN IMMEDIATE')
        yield conn


def home_date(member, now=None):
    return datetime.fromtimestamp(time() if now is None else now, ZoneInfo(member['timezone'])).date()


def add_task(conn, home, day, template, owner=None):
    write(conn, """INSERT INTO task_instance(id, household_id, template_code, plan_date, member_id,
                    title, minutes, steps) VALUES (:id,:home,:code,:day,:owner,:title,:minutes,:steps)
                    ON CONFLICT(household_id,template_code,plan_date) DO NOTHING""",
          id=str(uuid4()), home=home, day=day, owner=owner, code=template['code'],
          title=template['title'], minutes=template['minutes'], steps=template['steps'])


def dependency_met(conn, home, prerequisite, last_closed):
    if not prerequisite:
        return True
    result = one(conn, """SELECT 1 FROM task_instance
        WHERE household_id=:home AND template_code=:code
          AND status IN ('completed','already_clean') AND closed_date>=:since LIMIT 1""",
                 home=home, code=prerequisite, since=last_closed or '0000')
    return result is not None


def create_plan(conn, member, today):
    home, day = member['household_id'], today.isoformat()
    people = all_rows(conn, 'SELECT id, slot FROM member WHERE household_id=:home ORDER BY slot', home=home)
    templates = all_rows(conn, "SELECT * FROM task_template WHERE cadence<>'retired' ORDER BY code")
    if not templates:
        seed_templates(conn)
        templates = all_rows(conn, 'SELECT * FROM task_template ORDER BY code')

    existing = all_rows(conn, """SELECT template_code, member_id, minutes FROM task_instance
        WHERE household_id=:home AND plan_date=:day""", home=home, day=day)
    already = {task['template_code']: task for task in existing}
    history = all_rows(conn, """SELECT id, template_code, member_id, closed_date, plan_date, minutes, status
        FROM task_instance WHERE household_id=:home AND plan_date<=:day""", home=home, day=day)
    start = (today - timedelta(days=6)).isoformat()
    loads = {person['id']: 0 for person in people}
    recent = dict(loads)
    last_closed, last_done, backlog, active = {}, {}, {}, set()
    weekday = today.weekday()
    stove_window = (today - timedelta(days=weekday if weekday < 3 else weekday - 3)).isoformat()
    stove_planned = False
    for task in history:
        owner, code, closed = task['member_id'], task['template_code'], task['closed_date']
        if code == 'stove' and task['plan_date'] >= stove_window:
            stove_planned = True
        if owner in loads and code != 'pantry':
            if task['plan_date'] == day:
                loads[owner] += task['minutes']
            elif task['plan_date'] >= start:
                recent[owner] += task['minutes']
        if task['plan_date'] < day and task['status'] == 'planned':
            backlog[code] = task['id']
        if task['status'] == 'active':
            active.add(code)
        if closed:
            last_closed[code] = max(last_closed.get(code, ''), closed)
        if task['status'] == 'completed':
            last_done[(owner, code)] = max(last_done.get((owner, code), ''), closed)

    first_slot = today.toordinal() % 2 + 1
    budget = 25 if today.weekday() == 6 else 12
    candidates = []
    for template in templates:
        code, cadence = template['code'], template['cadence']
        if cadence == 'daily':
            candidates.append((DAILY.index(code) if code in DAILY else len(DAILY), 0, code, template))
        elif cadence == 'stove':
            if not stove_planned and code not in active:
                candidates.append((len(DAILY), 0, code, template))
        elif code not in already and code not in active and cadence in ('weekly','fortnight'):
            closed = last_closed.get(code)
            days = (today - date.fromisoformat(closed)).days if closed else 30
            threshold = {'weekly': 7, 'fortnight': 14}[cadence]
            if code in backlog or days >= threshold:
                candidates.append((len(DAILY) + 1, threshold - days, code, template))
    for _, _, code, template in sorted(candidates):
        if code in already and already[code]['member_id']:
            continue
        if not dependency_met(conn, home, template['prerequisite'], last_closed.get(code)):
            continue
        eligible = [person for person in people if template['cadence'] in ('daily','stove') or
                    loads[person['id']] + template['minutes'] <= budget]
        if not eligible:
            continue
        owner = min(eligible, key=lambda person: (
            loads[person['id']], recent[person['id']], last_done.get((person['id'], code), ''),
            person['slot'] != first_slot,
        ))['id']
        if code in already:
            write(conn, """UPDATE task_instance SET member_id=:owner, version=version+1
                WHERE household_id=:home AND plan_date=:day AND template_code=:code AND status='planned'""",
                  owner=owner, home=home, day=day, code=code)
        elif template['cadence'] not in ('daily','stove') and code in backlog:
            write(conn, '''UPDATE task_instance SET plan_date=:day, member_id=:owner, version=version+1
                WHERE id=:id''', day=day, owner=owner, id=backlog[code])
        else:
            add_task(conn, home, day, template, owner)
        loads[owner] += template['minutes']


def serialize_task(row):
    task = dict(row)
    task['steps'] = json.loads(task['steps'])
    task['checked'] = json.loads(task['checked'])
    return task


def open_session(conn, owner):
    return one(conn, "SELECT * FROM cleaning_session WHERE member_id=:owner AND status<>'finished'", owner=owner)


def points_balance(conn, owner):
    return one(conn, """SELECT
        (SELECT COALESCE(SUM(points),0) FROM points_entry WHERE member_id=:id) -
        (SELECT COALESCE(SUM(points),0) FROM point_spend WHERE member_id=:id) +
        (SELECT COALESCE(SUM(points),0) FROM daily_bonus WHERE member_id=:id) -
        (SELECT COALESCE(SUM(points),0) FROM redemption WHERE buyer_id=:id AND refunded_day IS NULL) AS balance""", id=owner)['balance']


def skipped_day(conn, owner, day):
    return one(conn, """SELECT 1 FROM point_spend WHERE member_id=:id AND kind='skip_day' AND day=:day""",
               id=owner, day=day) is not None


def streak_view(conn, owner, today):
    active_days = {date.fromisoformat(row['earned_date']) for row in all_rows(conn,
        'SELECT DISTINCT earned_date FROM points_entry WHERE member_id=:id AND earned_date<=:day',
        id=owner, day=today.isoformat())}
    skips = {date.fromisoformat(row['day']) for row in all_rows(conn,
        "SELECT day FROM point_spend WHERE member_id=:id AND kind='skip_day' AND day<=:day",
        id=owner, day=today.isoformat())}
    length = freezes = cleaned = 0
    history = []
    first_day = min(active_days | skips, default=today)
    last_week = today - timedelta(days=6)
    for offset in range((today - first_day).days + 1):
        day = first_day + timedelta(days=offset)
        if day in active_days:
            state = 'active'
            length += 1
            cleaned += 1
            if cleaned % 7 == 0:
                freezes = min(2, freezes + 1)
        elif day in skips:
            state = 'paid_skip'
        elif day == today:
            state = 'open'
        elif length and freezes:
            state = 'freeze'
            freezes -= 1
        else:
            state = 'missed'
            length = 0
        if day >= last_week:
            history.append({'date': day.isoformat(), 'state': state})
    return {'days': length, 'freezes': freezes, 'history': history}


def interval_close(conn, session, now):
    write(conn, 'UPDATE time_interval SET ended_at=MAX(:now, started_at) WHERE session_id=:id AND ended_at IS NULL',
          now=now, id=session)


def interval_open(conn, session, task, now):
    write(conn, """INSERT INTO time_interval(id,session_id,task_id,started_at)
        VALUES (:id,:session,:task,:now)""", id=str(uuid4()), session=session, task=task, now=now)


def finish_session(conn, session_id, now):
    interval_close(conn, session_id, now)
    write(conn, """UPDATE task_instance SET status='planned', session_id=NULL, version=version+1
        WHERE session_id=:id AND status='active'""", id=session_id)
    write(conn, """UPDATE cleaning_session SET status='finished', finished_at=:now, last_event_at=:now,
        version=version+1 WHERE id=:id""", id=session_id, now=now)
    write(conn, """UPDATE joint_session SET finished_at=(
        SELECT MAX(s.finished_at) FROM joint_participant j JOIN cleaning_session s ON s.id=j.session_id
        WHERE j.joint_id=joint_session.id)
        WHERE finished_at IS NULL
          AND id=(SELECT joint_id FROM joint_participant WHERE session_id=:id)
          AND (SELECT COUNT(*) FROM joint_participant j JOIN cleaning_session s ON s.id=j.session_id
               WHERE j.joint_id=joint_session.id AND s.status='finished')=2""", id=session_id)


def session_view(conn, session):
    result = dict(session)
    aggregate = one(conn, """SELECT COALESCE(SUM(ended_at-started_at),0) AS elapsed,
        MAX(CASE WHEN ended_at IS NULL THEN started_at END) AS running_since
        FROM time_interval WHERE session_id=:id AND discarded=0""", id=result['id'])
    active = one(conn, TASK_FIELDS + " WHERE t.session_id=:session AND t.status='active'",
                 session=result['id'])
    totals = one(conn, """SELECT COUNT(*) AS finished_tasks, COALESCE(SUM(p.points),0) AS points
        FROM task_instance t JOIN points_entry p ON p.task_id=t.id WHERE t.session_id=:id""", id=result['id'])
    return result | dict(aggregate) | dict(totals) | {'task': serialize_task(active) if active else None}


def today_view(conn, member):
    today = home_date(member)
    create_plan(conn, member, today)
    rows = all_rows(conn, TASK_FIELDS + """ WHERE t.household_id=:home AND t.plan_date=:day
        AND (p.cadence<>'retired' OR t.status<>'planned')
        ORDER BY CASE t.template_code WHEN 'dishes' THEN 0 WHEN 'trash' THEN 1
        WHEN 'tidy' THEN 2 WHEN 'table' THEN 3 ELSE 4 END, t.template_code""",
                    home=member['household_id'], day=today.isoformat())
    owner = member['id']
    tasks = [serialize_task(task) for task in rows]
    mine = [task for task in tasks if task['member_id'] in (None, owner)]
    protected = skipped_day(conn, owner, today.isoformat())
    choices = [] if protected else [task for task in mine if task['status'] == 'planned']
    recommended = next((task['id'] for task in choices if task['minutes'] <= 5),
                       choices[0]['id'] if choices else None)
    session = open_session(conn, owner)
    streak = streak_view(conn, owner, today)
    cushion = one(conn, "SELECT 1 FROM redemption WHERE household_id=:home AND code='cushion'",
                  home=member['household_id'])
    swaps = all_rows(conn, """SELECT s.id,s.proposer,a.title AS mine,b.title AS theirs
        FROM task_swap s JOIN task_instance a ON a.id=s.mine JOIN task_instance b ON b.id=s.theirs
        WHERE s.household_id=:home AND s.day=:day AND s.status='pending' AND (s.proposer=:id OR s.partner=:id)""",
        home=member['household_id'],day=today.isoformat(),id=owner)
    interval = one(conn, """SELECT i.id, i.ended_at-i.started_at AS seconds FROM time_interval i
        WHERE i.session_id=:id AND i.ended_at>i.started_at AND i.discarded=0 ORDER BY i.rowid DESC LIMIT 1""",
        id=session['id']) if session and session['status']=='paused' else None
    return {'swaps':[dict(row) for row in swaps], 'adjustable':dict(interval) if interval else None,
            'mel_cushion': bool(cushion), 'can_special': not choices and not session and not protected
            and not any(task['template_code']=='pantry' for task in tasks), 'date': today.isoformat(), 'tasks': tasks, 'recommended': recommended, 'balance': points_balance(conn, owner),
            'streak': streak, 'paid_skip': protected, 'skip_cost': SKIP_DAY_COST, 'transfer_cost': TRANSFER_COST,
            'can_skip_today': not session and not protected and streak['history'][-1]['state'] != 'active',
            'session': session_view(conn, session) if session else None}

