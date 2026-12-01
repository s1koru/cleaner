from alembic import op

revision = '0003_offline_sessions'
down_revision = '0002_cleaning'


def upgrade():
    op.execute('ALTER TABLE cleaning_session ADD COLUMN last_event_at INTEGER NOT NULL DEFAULT 0')
    op.execute("""UPDATE cleaning_session SET last_event_at=MAX(started_at, COALESCE(finished_at, 0),
        COALESCE((SELECT MAX(COALESCE(ended_at, started_at)) FROM time_interval
                  WHERE session_id=cleaning_session.id), 0))""")


def downgrade():
    op.execute('ALTER TABLE cleaning_session DROP COLUMN last_event_at')
