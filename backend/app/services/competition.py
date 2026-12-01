from datetime import datetime, time as midnight, timedelta
from zoneinfo import ZoneInfo

from backend.app.services.cleaning import all_rows, home_date, one, open_session, points_balance


def running_joint(conn, household):
    return one(conn, 'SELECT * FROM joint_session WHERE household_id=:home AND finished_at IS NULL',
               home=household)


def participants(conn, joint_id):
    return all_rows(conn, """SELECT j.member_id, m.display_name, s.id AS session_id,
        s.status, s.last_event_at, s.finished_at
        FROM joint_participant j JOIN member m ON m.id=j.member_id
        JOIN cleaning_session s ON s.id=j.session_id WHERE j.joint_id=:id ORDER BY m.slot""",
                    id=joint_id)


def competition_view(conn, member):
    owner, home = member['id'], member['household_id']
    rows = all_rows(conn, """SELECT s.id, s.member_id, s.finished_at, m.display_name,
        r.rating, r.comment, r.bonus_delta, SUM(p.points) AS base
        FROM cleaning_session s JOIN member m ON m.id=s.member_id
        JOIN task_instance t ON t.session_id=s.id JOIN points_entry p ON p.task_id=t.id
        LEFT JOIN session_review r ON r.session_id=s.id
        WHERE m.household_id=:home AND s.status='finished'
        GROUP BY s.id ORDER BY s.finished_at DESC, s.id""", home=home)
    pending, mine = [], []
    for row in rows:
        own_session = row['member_id'] == owner
        if own_session and len(mine) >= 12 or not own_session and (row['rating'] is not None or len(pending) >= 12):
            continue
        tasks = all_rows(conn, """SELECT t.title FROM task_instance t JOIN points_entry p ON p.task_id=t.id
            WHERE t.session_id=:id ORDER BY t.rowid""", id=row['id'])
        item = dict(row) | {'date': home_date(member, row['finished_at']).isoformat(),
                            'tasks': [task['title'] for task in tasks]}
        (mine if own_session else pending).append(item)
    joint = running_joint(conn, home)
    return {'pending': pending, 'mine': mine, 'personal_open': open_session(conn, owner) is not None,
            'joint': dict(joint) | {'participants': [dict(row) for row in participants(conn, joint['id'])]} if joint else None}


def week_start(day):
    return day - timedelta(days=day.weekday())


def interval_totals(conn, household, start_at, end_at, joint=None):
    rows = all_rows(conn, """SELECT s.member_id,
        SUM(MIN(COALESCE(i.ended_at,:end),:end)-MAX(i.started_at,:start)) AS active_seconds
        FROM time_interval i JOIN cleaning_session s ON s.id=i.session_id
        JOIN member m ON m.id=s.member_id LEFT JOIN joint_participant j ON j.session_id=s.id
        WHERE m.household_id=:home AND i.discarded=0 AND i.started_at<:end
            AND COALESCE(i.ended_at,:end)>:start AND (:joint IS NULL OR j.joint_id=:joint)
        GROUP BY s.member_id""", home=household, start=start_at, end=end_at, joint=joint)
    return {row['member_id']: row['active_seconds'] for row in rows}


def week_view(conn, member, monday, today, now):
    zone = ZoneInfo(member['timezone'])
    following = monday + timedelta(days=7)
    start_at = int(datetime.combine(monday, midnight(), zone).timestamp())
    end_at = min(now, int(datetime.combine(following, midnight(), zone).timestamp()))
    home = member['household_id']
    active = interval_totals(conn, home, start_at, end_at)
    people = all_rows(conn, 'SELECT id,display_name FROM member WHERE household_id=:home ORDER BY slot', home=home)
    members = []
    for person in people:
        owner = person['id']
        dates = {'start': monday.isoformat(), 'end': following.isoformat(), 'id': owner}
        totals = one(conn, """SELECT COUNT(*) AS tasks, COUNT(DISTINCT earned_date) AS days,
            COALESCE(SUM(points),0) AS base FROM points_entry
            WHERE member_id=:id AND earned_date>=:start AND earned_date<:end""", **dates)
        credits = one(conn, """SELECT
            (SELECT COALESCE(SUM(points),0) FROM daily_bonus WHERE member_id=:id AND day>=:start AND day<:end) AS bonus,
            (SELECT COALESCE(SUM(points),0) FROM point_spend WHERE member_id=:id AND day>=:start AND day<:end) +
            (SELECT COALESCE(SUM(points),0) FROM redemption WHERE buyer_id=:id AND bought_day>=:start AND bought_day<:end) AS spent,
            (SELECT COALESCE(SUM(points),0) FROM redemption WHERE buyer_id=:id AND refunded_day>=:start AND refunded_day<:end) AS refunded""",
                      **dates)
        members.append(dict(person) | dict(totals) | dict(credits) | {
            'earned': totals['base'] + credits['bonus'], 'balance': points_balance(conn, owner),
            'active_seconds': active.get(owner, 0),
        })
    joints = all_rows(conn, """SELECT id,started_at,finished_at FROM joint_session
        WHERE household_id=:home AND started_at<:end AND finished_at>:start
        ORDER BY finished_at DESC""", home=home, start=start_at, end=end_at)
    events = []
    for joint in joints:
        counts = interval_totals(conn, home, start_at, end_at, joint['id'])
        events.append({'id': joint['id'], 'date': home_date(member, joint['finished_at']).isoformat(),
                       'active_seconds': sum(counts.values()),
                       'members': [dict(person) | {'active_seconds': counts.get(person['id'], 0)} for person in people]})
    return {'start': monday.isoformat(), 'end': (following - timedelta(days=1)).isoformat(),
            'current': monday == week_start(today), 'members': members, 'joint_results': events,
            'active_seconds': sum(active.values())}
