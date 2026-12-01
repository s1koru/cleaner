from sqlalchemy import create_engine, event

from backend.app.config import DATABASE_URL, DATA_DIR

DATA_DIR.mkdir(parents=True, exist_ok=True)
engine = create_engine(DATABASE_URL, connect_args={'timeout': 5})


@event.listens_for(engine, 'connect')
def configure_sqlite(connection, _):
    cursor = connection.cursor()
    try:
        cursor.execute('PRAGMA foreign_keys=ON')
        cursor.execute('PRAGMA journal_mode=WAL')
        cursor.execute('PRAGMA busy_timeout=5000')
    finally:
        cursor.close()

