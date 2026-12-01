import os
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from backend.app.db import engine


def copy_database(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as origin, \
                closing(sqlite3.connect(temporary)) as target:
            origin.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('Проверка целостности SQLite не пройдена.')
            target.execute('SELECT version_num FROM alembic_version').fetchone()
        os.replace(temporary,destination)
    finally:
        temporary.unlink(missing_ok=True)


def backup_database(path):
    live=Path(engine.url.database).resolve()
    destination=Path(path).resolve()
    if destination==live or destination.exists():
        raise ValueError('Укажи новый файл для резервной копии.')
    copy_database(live,destination)
    return destination


def restore_database(path, safeguard):
    live=Path(engine.url.database).resolve()
    source=Path(path).resolve()
    if source==live:
        raise ValueError('Выбери файл резервной копии.')
    if any(Path(str(live)+suffix).exists() for suffix in ('-wal','-shm','-journal')):
        raise ValueError('Останови серверы Cleaner и проверь, что SQLite закрыла журнал.')
    if live.exists():
        backup_database(safeguard)
    copy_database(source,live)
    return live
