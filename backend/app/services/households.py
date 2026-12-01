from hashlib import sha256
from secrets import token_urlsafe
from time import time
from uuid import uuid4

from sqlalchemy import text

ZONES = [('kitchen', 'Кухня'), ('hallway', 'Коридор'), ('bathroom', 'Туалет'),
         ('room', 'Комната'), ('pantry', 'Кладовая')]


def digest(value: str) -> str:
    return sha256(value.encode()).hexdigest()


def issue_invite(conn, household_id: str, slot: int) -> tuple[str, int]:
    now = int(time())
    code = token_urlsafe(24)
    expires_at = now + 86_400
    params = {'home': household_id, 'slot': slot, 'now': now,
              'hash': digest(code), 'expires': expires_at}
    conn.execute(text('''UPDATE invite SET expires_at=:now
        WHERE household_id=:home AND slot=:slot AND used_at IS NULL AND expires_at>:now'''), params)
    conn.execute(text('''INSERT INTO invite(token_hash, household_id, slot, expires_at)
        VALUES (:hash, :home, :slot, :expires)'''), params)
    return code, expires_at


def seed_zones(conn):
    conn.execute(text('''INSERT INTO zone(id, code, name, position) VALUES (:id, :code, :name, :position)
        ON CONFLICT(code) DO NOTHING'''), [
            {'id': str(uuid4()), 'code': code, 'name': name, 'position': position}
            for position, (code, name) in enumerate(ZONES)
        ])

