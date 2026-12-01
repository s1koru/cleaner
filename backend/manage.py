import argparse
import base64
import sqlite3
from pathlib import Path
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from dotenv import dotenv_values, set_key
from sqlalchemy import text

from backend.app.config import ENV_FILE
from backend.app.db import engine
from backend.app.services.backups import backup_database, restore_database
from backend.app.services.households import issue_invite, seed_zones


def base64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def init_secrets():
    ENV_FILE.touch(exist_ok=True)
    values = dotenv_values(ENV_FILE)
    public, private = values.get('VAPID_PUBLIC_KEY'), values.get('VAPID_PRIVATE_KEY')
    if public and private:
        print('Ключи Web Push уже настроены.')
        return
    if public or private:
        raise SystemExit('Указан только один ключ Web Push. Восстановите пару из резервной копии.')
    key = ec.generate_private_key(ec.SECP256R1())
    public = key.public_key().public_bytes(serialization.Encoding.X962,
                                           serialization.PublicFormat.UncompressedPoint)
    private = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
                                serialization.NoEncryption())
    set_key(str(ENV_FILE), 'VAPID_PRIVATE_KEY', base64url(private))
    set_key(str(ENV_FILE), 'VAPID_PUBLIC_KEY', base64url(public))
    print('Созданы ключи Web Push. Укажите VAPID_SUBJECT в .env.')


def init_home(name):
    with engine.begin() as conn:
        conn.exec_driver_sql('BEGIN IMMEDIATE')
        conn.execute(text("""INSERT INTO household(id, name, singleton, timezone)
            VALUES (:id, :name, 1, 'Europe/Moscow') ON CONFLICT(singleton) DO NOTHING"""),
                     {'id': str(uuid4()), 'name': name})
        seed_zones(conn)
        home = conn.execute(text('SELECT id FROM household WHERE singleton=1')).scalar_one()
        first = conn.execute(text('SELECT 1 FROM member WHERE household_id=:id AND slot=1'),
                             {'id': home}).scalar()
        result = None if first else issue_invite(conn, home, 1)
    if result:
        print(f'Код первого участника, действует 24 часа: {result[0]}')
    else:
        print('Первый участник уже зарегистрирован.')


def revoke_sessions(login):
    with engine.begin() as conn:
        result = conn.execute(text("""DELETE FROM auth_session
            WHERE member_id IN (SELECT id FROM member WHERE login=:login)"""),
                              {'login': login.strip().casefold()})
    print(f'Отозвано сессий: {result.rowcount}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('init-secrets')
    home = commands.add_parser('init-home')
    home.add_argument('--name', default='Солнечный дом')
    revoke = commands.add_parser('revoke-sessions')
    revoke.add_argument('login')
    backup = commands.add_parser('backup')
    backup.add_argument('path')
    restore = commands.add_parser('restore')
    restore.add_argument('path')
    restore.add_argument('--save-current', required=True)
    args = parser.parse_args()
    if args.command in ('backup', 'restore'):
        try:
            print(backup_database(args.path) if args.command == 'backup'
                  else restore_database(args.path, args.save_current))
        except (OSError, ValueError, sqlite3.Error) as exc:
            parser.exit(1, str(exc) + '\n')
        raise SystemExit(0)
    if args.command == 'init-secrets':
        init_secrets()
    elif args.command == 'init-home':
        name = args.name.strip()
        if not 1 <= len(name) <= 80:
            parser.error('Название дома должно содержать от 1 до 80 символов.')
        init_home(name)
    else:
        revoke_sessions(args.login)

