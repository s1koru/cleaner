import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

sandbox = TemporaryDirectory()
os.environ['DATA_DIR'] = sandbox.name
os.environ['DATABASE_URL'] = f'sqlite:///{Path(sandbox.name).as_posix()}/test.sqlite3'
os.environ['PUBLIC_ORIGIN'] = 'http://127.0.0.1:8765'

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from backend.app.config import PUBLIC_ORIGIN
from backend.app.db import engine
from backend.app.main import app
from backend.manage import init_home

ORIGIN = {'Origin': PUBLIC_ORIGIN}


def tearDownModule():
    engine.dispose()
    sandbox.cleanup()


class HouseholdTest(TestCase):
    def test_join_race_and_profile_isolation(self):
        from contextlib import redirect_stdout
        from io import StringIO

        command.upgrade(Config('backend/alembic.ini'), 'head')
        with redirect_stdout(StringIO()) as output:
            init_home('Тестовый дом')
        first_code = output.getvalue().strip().rsplit(' ', 1)[-1]
        first = TestClient(app, base_url=PUBLIC_ORIGIN)
        self.assertEqual(first.get('/health/ready').status_code, 200)
        self.assertEqual(first.get('/api/v1/zones').status_code, 401)
        response = first.post('/api/v1/join', headers=ORIGIN, json={
            'code': first_code, 'display_name': 'Первый', 'login': 'first', 'password': 'example-password',
        })
        self.assertEqual(response.status_code, 201, response.text)
        self.assertIn('HttpOnly', response.headers['set-cookie'])
        first_headers = ORIGIN | {'X-CSRF-Token': response.json()['csrf_token']}
        from backend.app.config import IOS_ORIGIN
        if IOS_ORIGIN:
            ios = TestClient(app, base_url=PUBLIC_ORIGIN)
            origin = {'Origin': IOS_ORIGIN}
            before = ios.options('/api/v1/login', headers=origin | {
                'Access-Control-Request-Method': 'POST',
                'Access-Control-Request-Headers': 'authorization,content-type',
            })
            self.assertEqual(before.headers['access-control-allow-origin'], IOS_ORIGIN)
            sign_in = ios.post('/api/v1/login', headers=origin, json={
                'login': 'first', 'password': 'example-password',
            })
            self.assertEqual(sign_in.status_code, 200, sign_in.text)
            self.assertNotIn('set-cookie', sign_in.headers)
            session = sign_in.json()
            authenticated = origin | {'Authorization': 'Bearer ' + session['access_token']}
            self.assertEqual(ios.get('/api/v1/me', headers=authenticated).status_code, 200)
            self.assertEqual(ios.get('/api/v1/me', headers=authenticated | {'Origin': 'https://other.invalid'}).status_code, 401)
            self.assertEqual(ios.post('/api/v1/logout', headers=authenticated).status_code, 403)
            self.assertEqual(ios.post('/api/v1/logout', headers=authenticated | {
                'X-CSRF-Token': session['csrf_token'],
            }).status_code, 204)
            self.assertEqual(ios.get('/api/v1/me', headers=authenticated).status_code, 401)
        self.assertEqual(first.post('/api/v1/invites', headers=ORIGIN).status_code, 403)
        bad_origin = first_headers | {'Origin': 'https://another.example'}
        self.assertEqual(first.post('/api/v1/invites', headers=bad_origin).status_code, 403)
        invite = first.post('/api/v1/invites', headers=first_headers)
        self.assertEqual(invite.status_code, 201, invite.text)

        def join_partner(index):
            user = TestClient(app, base_url=PUBLIC_ORIGIN)
            result = user.post('/api/v1/join', headers=ORIGIN, json={
                'code': invite.json()['code'], 'display_name': 'Второй', 'login': f'second{index}',
                'password': 'partner-password',
            })
            return user, result

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(join_partner, range(2)))
        self.assertEqual(sorted(response.status_code for _, response in results), [201, 409])
        second, second_result = next((user, result) for user, result in results if result.status_code == 201)
        self.assertEqual(first.get('/api/v1/me').json()['partner_name'], 'Второй')
        self.assertEqual(second.get('/api/v1/me').json()['partner_name'], 'Первый')
        zones = first.get('/api/v1/zones').json()
        self.assertEqual(len(zones), 5)
        self.assertEqual(zones, second.get('/api/v1/zones').json())
        second_headers = ORIGIN | {'X-CSRF-Token': second_result.json()['csrf_token']}
        self.assertEqual(second.post('/api/v1/invites', headers=second_headers).status_code, 403)
        self.assertEqual(second.post('/api/v1/logout', headers=second_headers).status_code, 204)
        self.assertEqual(second.get('/api/v1/me').status_code, 401)
        self.assertEqual(first.get('/api/v1/me').status_code, 200)


        plan = first.get('/api/v1/today').json()
        self.assertEqual(len({task['template_code'] for task in plan['tasks']}), len(plan['tasks']))
        self.assertEqual(plan['tasks'], first.get('/api/v1/today').json()['tasks'])
        task = next(task for task in plan['tasks'] if task['id'] == plan['recommended'])
        self.assertEqual(task['member_id'], first.get('/api/v1/me').json()['id'])

        def post(client, path, headers, version, key, **payload):
            return client.post('/api/v1/' + path, headers=headers | {'Idempotency-Key': key},
                               json={'expected_version': version} | payload)

        second_again = second.post('/api/v1/login', headers=ORIGIN, json={
            'login': 'second0' if results[0][1].status_code == 201 else 'second1',
            'password': 'partner-password',
        })
        self.assertEqual(second_again.status_code, 200)
        second_headers = ORIGIN | {'X-CSRF-Token': second_again.json()['csrf_token']}
        path = f"tasks/{task['id']}"
        self.assertEqual(post(second, path + '/start', second_headers, task['version'], 'theirs-01').status_code, 403)
        started = post(first, path + '/start', first_headers, task['version'], 'start-001')
        self.assertEqual(started.status_code, 200, started.text)
        active = started.json()['session']
        active_task = active['task']
        pause = post(first, f"sessions/{active['id']}/pause", first_headers, active['version'], 'pause-001')
        self.assertEqual(pause.status_code, 200, pause.text)
        self.assertIsNone(pause.json()['session']['running_since'])
        resume = post(first, f"sessions/{active['id']}/resume", first_headers,
                      pause.json()['session']['version'], 'resume-01')
        self.assertEqual(resume.status_code, 200, resume.text)
        self.assertIsNotNone(resume.json()['session']['running_since'])
        self.assertEqual(post(first, path + '/complete', first_headers, active_task['version'], 'early-001').status_code, 409)
        checks = list(range(len(active_task['steps'])))
        checked = post(first, path + '/steps', first_headers, active_task['version'], 'steps-001', checked=checks)
        self.assertEqual(checked.status_code, 200, checked.text)
        version = checked.json()['session']['task']['version']
        done = post(first, path + '/complete', first_headers, version, 'complete-1')
        self.assertEqual(done.status_code, 200, done.text)
        self.assertEqual(done.json()['balance'], task['minutes'])
        self.assertEqual(post(first, path + '/complete', first_headers, version, 'complete-1').json(), done.json())
        self.assertEqual(post(first, path + '/complete', first_headers, version, 'complete-2').status_code, 409)
        partner_view = second.get('/api/v1/today').json()
        self.assertEqual(next(item for item in partner_view['tasks'] if item['id'] == task['id'])['status'], 'completed')
        finished = post(first, f"sessions/{active['id']}/finish", first_headers,
                        done.json()['session']['version'], 'finish-01')
        self.assertEqual(finished.status_code, 200, finished.text)
        self.assertEqual(finished.json()['result']['finished_tasks'], 1)
        self.assertIsNone(finished.json()['session'])
        self.assertEqual(first.get('/api/v1/today').json()['balance'], task['minutes'])

        from datetime import datetime, timedelta
        from unittest.mock import patch
        from zoneinfo import ZoneInfo

        # Replay events after midnight with their original dates and pause length.
        day = datetime.fromisoformat(plan['date']).replace(tzinfo=ZoneInfo('Europe/Moscow'))
        midnight = int((day + timedelta(days=1)).timestamp())
        with patch('backend.app.services.cleaning.time', return_value=midnight - 120), \
                patch('backend.app.api.cleaning.time', return_value=midnight - 120):
            next_plan = first.get('/api/v1/today').json()
            next_task = next(item for item in next_plan['tasks'] if item['id'] == next_plan['recommended'])
            next_path = f"tasks/{next_task['id']}"
            started = post(first, next_path + '/start', first_headers, next_task['version'], 'offline-start')
            self.assertEqual(started.status_code, 200, started.text)
            session = started.json()['session']

        with patch('backend.app.services.cleaning.time', return_value=midnight + 120), \
                patch('backend.app.api.cleaning.time', return_value=midnight + 120):
            session_path = f"sessions/{session['id']}"
            too_early = post(first, session_path + '/pause', first_headers, session['version'],
                             'offline-early', occurred_at=midnight - 121)
            self.assertEqual(too_early.json()['code'], 'event_order')
            future = post(first, session_path + '/pause', first_headers, session['version'],
                          'offline-future', occurred_at=midnight + 181)
            self.assertEqual(future.json()['code'], 'future_event')
            paused = post(first, session_path + '/pause', first_headers, session['version'],
                          'offline-pause', occurred_at=midnight - 100)
            self.assertEqual(paused.json()['session']['elapsed'], 20, paused.text)
            resumed = post(first, session_path + '/resume', first_headers, paused.json()['session']['version'],
                           'offline-resume', occurred_at=midnight - 80)
            self.assertEqual(resumed.json()['session']['running_since'], midnight - 80, resumed.text)
            current_task = resumed.json()['session']['task']
            checks = list(range(len(current_task['steps'])))
            checked = post(first, next_path + '/steps', first_headers, current_task['version'],
                           'offline-steps', checked=checks, occurred_at=midnight - 65)
            self.assertEqual(checked.status_code, 200, checked.text)
            version = checked.json()['session']['task']['version']
            completed = post(first, next_path + '/complete', first_headers, version,
                             'offline-complete', occurred_at=midnight - 60)
            self.assertEqual(completed.status_code, 200, completed.text)
            self.assertEqual(completed.json()['session']['elapsed'], 40)
            duplicate = post(first, next_path + '/complete', first_headers, version,
                             'offline-complete', occurred_at=midnight - 60)
            self.assertEqual(duplicate.json(), completed.json())
            end = post(first, session_path + '/finish', first_headers, completed.json()['session']['version'],
                       'offline-finish', occurred_at=midnight + 60)
            self.assertEqual(end.json()['result']['finished_at'], midnight + 60, end.text)

        with engine.connect() as conn:
            entries = conn.exec_driver_sql('SELECT earned_date FROM points_entry WHERE task_id=?',
                                           (next_task['id'],)).scalars().all()
        self.assertEqual(entries, [plan['date']])

        from backend.app.services.cleaning import add_task, create_plan, one, streak_view, transaction, write

        owner = first.get('/api/v1/me').json()['id']
        partner = second.get('/api/v1/me').json()['id']
        day = (day + timedelta(days=7 - day.weekday())).date()
        later = int(datetime.combine(day, datetime.min.time(), ZoneInfo('Europe/Moscow')).timestamp()) + 3600
        with transaction() as conn:
            home = one(conn, 'SELECT id,timezone FROM household')
            member = {'id': owner, 'household_id': home['id'], 'timezone': home['timezone']}
            for delta in range(7):
                create_plan(conn, member, day + timedelta(days=delta))
            dates = conn.exec_driver_sql("""SELECT plan_date FROM task_instance WHERE template_code='stove'
                AND plan_date>=? AND plan_date<? ORDER BY plan_date""",
                                        (day.isoformat(), (day + timedelta(days=7)).isoformat())).scalars().all()
            self.assertEqual(dates, [day.isoformat(), (day + timedelta(days=3)).isoformat()])
            conn.exec_driver_sql('UPDATE points_entry SET points=100, earned_date=? WHERE task_id=?',
                                 ((day - timedelta(days=1)).isoformat(), next_task['id']))
            ids = {}
            for code in ('bath-floor', 'laundry', 'hall-rug'):
                add_task(conn, home['id'], day.isoformat(), one(conn,
                    'SELECT * FROM task_template WHERE code=:code', code=code), owner)
                row = one(conn, 'SELECT id,version FROM task_instance WHERE template_code=:code AND plan_date=:day',
                          code=code, day=day.isoformat())
                write(conn, 'UPDATE task_instance SET member_id=:owner WHERE id=:id', owner=owner, id=row['id'])
                ids[code] = row

        with patch('backend.app.services.cleaning.time', return_value=later), \
                patch('backend.app.api.cleaning.time', return_value=later):
            rug = ids['hall-rug']
            path = f"tasks/{rug['id']}/transfer"
            transfer = post(first, path, first_headers, rug['version'], 'transfer-one')
            self.assertEqual(transfer.status_code, 200, transfer.text)
            self.assertEqual(post(first, path, first_headers, rug['version'], 'transfer-one').json(), transfer.json())
            self.assertEqual(next(item for item in transfer.json()['tasks'] if item['id'] == rug['id'])['member_id'], partner)
            floor = ids['bath-floor']
            path = f"tasks/{floor['id']}"
            started = post(first, path + '/start', first_headers, floor['version'], 'floor-start')
            self.assertEqual(started.status_code, 200, started.text)
            session = started.json()['session']
            denied = post(first, path + '/steps', first_headers, session['task']['version'], 'floor-order', checked=[1])
            self.assertEqual(denied.json()['code'], 'step_order')
            unwound = post(first, f"sessions/{session['id']}/finish", first_headers, session['version'], 'floor-finish')
            self.assertEqual(unwound.status_code, 200, unwound.text)

            laundry = ids['laundry']
            path = f"tasks/{laundry['id']}"
            started = post(first, path + '/start', first_headers, laundry['version'], 'laundry-start')
            self.assertEqual(started.status_code, 200, started.text)
            session = started.json()['session']
            first_step = post(first, path + '/steps', first_headers, session['task']['version'], 'laundry-load', checked=[0])
            second_step = post(first, path + '/steps', first_headers,
                               first_step.json()['session']['task']['version'], 'laundry-wash', checked=[0, 1])
            session = second_step.json()['session']
            self.assertEqual(session['status'], 'paused')
            denied = post(first, path + '/steps', first_headers, session['task']['version'], 'laundry-dry', checked=[0, 1, 2])
            self.assertEqual(denied.json()['code'], 'laundry_waiting')
            done = post(first, f"sessions/{session['id']}/finish", first_headers, session['version'], 'laundry-finish')
            self.assertEqual(done.status_code, 200, done.text)
            skip_headers = first_headers | {'Idempotency-Key': 'paid-skip-1'}
            skip_request = {'expected_date': day.isoformat()}
            protected = first.post('/api/v1/today/skip', headers=skip_headers, json=skip_request)
            self.assertEqual(protected.status_code, 200, protected.text)
            self.assertEqual(protected.json()['balance'], transfer.json()['balance'] - 30)
            self.assertEqual(protected.json()['streak']['history'][-1]['state'], 'paid_skip')
            self.assertEqual(first.post('/api/v1/today/skip', headers=skip_headers, json=skip_request).json(), protected.json())
            duplicate = first.post('/api/v1/today/skip', headers=skip_headers | {'Idempotency-Key': 'paid-skip-2'}, json=skip_request)
            self.assertEqual(duplicate.json()['code'], 'already_skipped')
        with transaction() as conn:
            streak = streak_view(conn, owner, day + timedelta(days=1))
            self.assertEqual(streak['days'], protected.json()['streak']['days'])

        sunday = day + timedelta(days=13)
        monday = sunday + timedelta(days=1)
        boundary = int(datetime.combine(monday, datetime.min.time(), ZoneInfo('Europe/Moscow')).timestamp())
        with transaction() as conn:
            for code, session_id, points, closed in (
                ('dishes', 'rated-session-1', 12, sunday),
                ('trash', 'rated-session-2', 3, sunday),
            ):
                add_task(conn, home['id'], closed.isoformat(), one(conn,
                    'SELECT * FROM task_template WHERE code=:code', code=code), owner)
                row = one(conn, 'SELECT id FROM task_instance WHERE template_code=:code AND plan_date=:day',
                          code=code, day=closed.isoformat())
                write(conn, """INSERT INTO cleaning_session(id,member_id,status,started_at,finished_at,last_event_at)
                    VALUES(:id,:owner,'finished',:start,:end,:end)""",
                      id=session_id, owner=owner, start=boundary-1800, end=boundary-60)
                write(conn, """UPDATE task_instance SET status='completed',session_id=:session,closed_date=:day
                    WHERE id=:id""", id=row['id'], session=session_id, day=closed.isoformat())
                write(conn, """INSERT INTO points_entry(task_id,member_id,points,earned_date)
                    VALUES(:task,:owner,:points,:day)""", task=row['id'], owner=owner, points=points, day=closed.isoformat())

        def competition_post(client, path, headers, body, key):
            return client.post('/api/v1/' + path, headers=headers | {'Idempotency-Key': key}, json=body)

        with patch('backend.app.api.competition.time', return_value=boundary + 3600), \
                patch('backend.app.services.cleaning.time', return_value=boundary + 3600):
            def rate(client, headers, number, rating, key):
                return competition_post(client, f'sessions/rated-session-{number}/review', headers,
                                        {'rating': rating, 'comment': 'Готово'}, key)

            denied = rate(first, first_headers, 1, 4, 'review-self')
            self.assertEqual(denied.json()['code'], 'self_review')
            initial = rate(second, second_headers, 1, 4, 'review-first')
            self.assertEqual(initial.status_code, 200, initial.text)
            self.assertEqual(rate(second, second_headers, 1, 4, 'review-first').json(), initial.json())
            improved = rate(second, second_headers, 2, 5, 'review-second')
            self.assertEqual(improved.status_code, 200, improved.text)
            mine = first.get('/api/v1/competition').json()['mine']
            self.assertEqual({row['id']: row['bonus_delta'] for row in mine if row['id'].startswith('rated-')},
                             {'rated-session-1': 4, 'rated-session-2': 1})
            previous = first.get('/api/v1/weeks', params={'start': sunday.isoformat()}).json()['members'][0]
            self.assertEqual((previous['base'], previous['bonus'], previous['earned']), (15, 5, 20))
            self.assertEqual(first.get('/api/v1/weeks').json()['members'][0]['bonus'], 0)

        with patch('backend.app.api.competition.time', return_value=boundary - 450):
            started = competition_post(first, 'joint-sessions', first_headers, {}, 'joint-start')
            self.assertEqual(started.status_code, 200, started.text)
            joint = second.get('/api/v1/competition').json()['joint']
            self.assertEqual(len(joint['participants']), 1)
            joined = competition_post(second, f"joint-sessions/{joint['id']}/join", second_headers, {}, 'joint-join')
            self.assertEqual(joined.status_code, 200, joined.text)
        joint = first.get('/api/v1/competition').json()['joint']
        self.assertEqual(len(joint['participants']), 2)
        with transaction() as conn:
            for number, person in enumerate(joint['participants']):
                row = one(conn, 'SELECT id FROM task_instance WHERE session_id=:id', id='rated-session-' + str(number + 1))
                write(conn, """INSERT INTO time_interval(id,session_id,task_id,started_at,ended_at)
                    VALUES(:id,:session,:task,:start,:end)""", id='joint-time-' + str(number),
                      session=person['session_id'], task=row['id'], start=boundary-450, end=boundary+450)
        with patch('backend.app.api.competition.time', return_value=boundary + 450):
            path = f"joint-sessions/{joint['id']}/finish"
            not_confirmed = competition_post(first, path, first_headers, {'confirmed': False}, 'joint-no')
            self.assertEqual(not_confirmed.json()['code'], 'joint_confirmation')
            ended = competition_post(first, path, first_headers, {'confirmed': True}, 'joint-finish')
            self.assertEqual(ended.status_code, 200, ended.text)
            current = first.get('/api/v1/weeks').json()
            previous = first.get('/api/v1/weeks', params={'start': sunday.isoformat()}).json()
            self.assertEqual(current['joint_results'][0]['active_seconds'], 900)
            self.assertEqual(previous['joint_results'][0]['active_seconds'], 900)
            self.assertEqual([item['active_seconds'] for item in current['joint_results'][0]['members']], [450, 450])
            self.assertIsNone(first.get('/api/v1/competition').json()['joint'])

        from io import BytesIO
        from PIL import Image
        from backend.app.services import reminders

        with transaction() as conn:
            write(conn, 'UPDATE points_entry SET points=200 WHERE member_id=:owner', owner=owner)
        def reward(client, headers, route, payload, key, method='POST'):
            return client.request(method,'/api/v1/'+route,json=payload,
                                  headers=headers | {'Idempotency-Key':key})
        starting = first.get('/api/v1/rewards').json()['balance']
        gift={'code':'postcard','version':1}
        bought=reward(first,first_headers,'redemptions',gift,'postcard-one')
        self.assertEqual(bought.status_code,200,bought.text)
        self.assertEqual(bought.json()['balance'],starting-15)
        self.assertEqual(reward(first,first_headers,'redemptions',gift,'postcard-one').json(),bought.json())
        sealed=second.get('/api/v1/rewards').json()['history'][0]
        self.assertEqual(sealed['status'],'sealed')
        opened=reward(second,second_headers,'redemptions/'+sealed['id'],{'action':'open'},'open-gift')
        self.assertEqual(opened.json()['history'][0]['status'],'opened')
        terms=reward(first,first_headers,'rewards/wish',{'version':1,'title':'Книга','points':20,'ceiling':1200},
                     'wish-terms','PATCH')
        self.assertEqual(terms.status_code,200,terms.text)
        wish={'code':'wish','version':2}
        self.assertEqual(reward(first,first_headers,'redemptions',wish,'wish-early').status_code,409)
        for client,headers in ((first,first_headers),(second,second_headers)):
            self.assertEqual(reward(client,headers,'rewards/wish/approve',{'version':2},'agree-wish').status_code,200)
        redemption=reward(first,first_headers,'redemptions',wish,'wish-buy')
        self.assertEqual(redemption.status_code,200,redemption.text)
        self.assertEqual(redemption.json()['balance'],starting-35)
        path='redemptions/'+redemption.json()['history'][0]['id']
        refund=reward(second,second_headers,path,{'action':'cancel'},'wish-return')
        self.assertEqual(refund.status_code,200,refund.text)
        self.assertEqual(reward(second,second_headers,path,{'action':'cancel'},'wish-return').json(),refund.json())
        self.assertEqual(first.get('/api/v1/rewards').json()['balance'],starting-15)
        self.assertIn('window',[row['code'] for row in second.get('/api/v1/rewards').json()['chapters']])

        raw=BytesIO()
        Image.new('RGB',(3,3),'white').save(raw,'PNG')
        photo=f'/api/v1/photos/{task["id"]}/after'
        self.assertEqual(second.put(photo,headers=second_headers,content=raw.getvalue()).status_code,404)
        self.assertEqual(first.put(photo,headers=first_headers,content=raw.getvalue()).status_code,204)
        self.assertEqual(second.get(photo).headers['content-type'],'image/jpeg')
        self.assertEqual(TestClient(app,base_url=PUBLIC_ORIGIN).get(photo).status_code,401)
        self.assertEqual(first.delete(photo,headers=first_headers).status_code,204)

        with transaction() as conn:
            write(conn, """INSERT INTO push_subscription(id,member_id,endpoint,p256dh,auth)
                VALUES('mock',:owner,'https://web.push.apple.com/mock','p','a')""",owner=owner)
        reminder_time=int(datetime.combine(monday,datetime.min.time(),ZoneInfo('Europe/Moscow')).timestamp())+17*3600+600
        with patch.object(reminders.push,'public_key','test'), patch.object(reminders.push,'private_key','test'), \
             patch.object(reminders.push,'subject','test'), patch.object(reminders,'time',return_value=reminder_time), \
             patch.object(reminders.push,'deliver',return_value=201) as sent:
            reminders.tick()
            reminders.tick()
            self.assertEqual(sent.call_count,1)
            self.assertIn(monday.isoformat(),sent.call_args.args[1]['tag'])

        balance=first.get('/api/v1/rewards').json()['balance']
        with transaction() as conn:
            write(conn, """INSERT INTO point_spend(id,member_id,kind,points,day,task_id)
                VALUES('race-fixture',:owner,'transfer',:amount,:day,:task)""",
                owner=owner,amount=balance-20,day=monday.isoformat(),task=task['id'])
        def buy_at_once(index):
            return reward(first,first_headers,'redemptions',gift,'race-gift-'+str(index)).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(buy_at_once,range(2))),[200,409])
        self.assertEqual(first.get('/api/v1/rewards').json()['balance'],5)

        from backend.app.services.backups import backup_database, copy_database
        with TemporaryDirectory() as folder:
            snapshot=backup_database(Path(folder)/'backup.sqlite')
            restore=Path(folder)/'restored.sqlite'
            copy_database(snapshot,restore)
            from contextlib import closing
            from sqlite3 import connect
            with closing(connect(restore)) as connection:
                self.assertEqual(connection.execute('SELECT COUNT(*) FROM redemption').fetchone()[0],3)

        plan=first.get('/api/v1/today').json()
        own_task=next(row for row in plan['tasks'] if row['status']=='planned' and row['member_id']==owner)
        other_task=next(row for row in plan['tasks'] if row['status']=='planned' and row['member_id']!=owner)
        payload={'mine':own_task['id'],'theirs':other_task['id'],
                 'mine_version':own_task['version'],'theirs_version':other_task['version']}
        offer=reward(first,first_headers,'swaps',payload,'offer-swap')
        self.assertEqual(offer.status_code,200,offer.text)
        swap_id=offer.json()['swaps'][0]['id']
        self.assertEqual(reward(first,first_headers,'swaps/'+swap_id,{'action':'accept'},'self-accept').status_code,404)
        accepted=reward(second,second_headers,'swaps/'+swap_id,{'action':'accept'},'accept-swap')
        self.assertEqual(accepted.status_code,200,accepted.text)
        self.assertEqual(next(row['member_id'] for row in accepted.json()['tasks'] if row['id']==own_task['id']),
                         second.get('/api/v1/me').json()['id'])
