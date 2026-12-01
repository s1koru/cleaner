import logging
from datetime import datetime
from time import time
from zoneinfo import ZoneInfo

import httpx

from backend.app.api import push
from backend.app.services.cleaning import one, transaction, write

MOSCOW = ZoneInfo('Europe/Moscow')
log = logging.getLogger(__name__)


def tick():
    if not (push.public_key and push.private_key and push.subject):
        return
    now = int(time())
    local = datetime.fromtimestamp(now, MOSCOW)
    if local.hour != 17 or local.minute >= 30:
        return
    day = local.date().isoformat()
    with transaction() as conn:
        write(conn, """INSERT INTO reminder_delivery(subscription_id,day,next_attempt)
            SELECT id,:day,:now FROM push_subscription WHERE true ON CONFLICT DO NOTHING""", day=day,now=now)
        subscription = one(conn, """SELECT s.* FROM reminder_delivery r JOIN push_subscription s ON s.id=r.subscription_id
            WHERE r.day=:day AND r.done=0 AND r.next_attempt<=:now ORDER BY r.next_attempt LIMIT 1""",day=day,now=now)
        if not subscription:
            return
        write(conn, """UPDATE reminder_delivery SET next_attempt=:next WHERE subscription_id=:id AND day=:day""",
              next=now+120,id=subscription['id'],day=day)
    try:
        status = push.deliver(subscription, {
            'title':'Мел и солнечный дом',
            'body':'Есть 5 минут? Давай освободим раковину',
            'url':'/today','tag':'cleaner-reminder-'+day,
        })
    except httpx.HTTPError:
        log.warning('Web Push delivery will retry')
        return
    with transaction() as conn:
        if status in (404,410):
            write(conn,'DELETE FROM push_subscription WHERE id=:id AND endpoint=:endpoint AND member_id=:owner',
                  id=subscription['id'],endpoint=subscription['endpoint'],owner=subscription['member_id'])
        elif 200 <= status < 300 or (400 <= status < 500 and status not in (408,429)):
            write(conn,'UPDATE reminder_delivery SET done=1 WHERE subscription_id=:id AND day=:day',
                  id=subscription['id'],day=day)
