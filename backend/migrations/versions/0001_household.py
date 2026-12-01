from alembic import op

revision = '0001_household'
down_revision = None


def upgrade():
    op.execute('''CREATE TABLE household (
        id TEXT PRIMARY KEY, name TEXT NOT NULL,
        singleton INTEGER NOT NULL UNIQUE CHECK (singleton = 1), timezone TEXT NOT NULL
    )''')
    op.execute('''CREATE TABLE member (
        id TEXT PRIMARY KEY, household_id TEXT NOT NULL REFERENCES household(id),
        slot INTEGER NOT NULL CHECK (slot IN (1, 2)), login TEXT NOT NULL UNIQUE,
        display_name TEXT NOT NULL, password_hash TEXT NOT NULL, UNIQUE(household_id, slot)
    )''')
    op.execute('''CREATE TABLE invite (
        token_hash TEXT PRIMARY KEY, household_id TEXT NOT NULL REFERENCES household(id),
        slot INTEGER NOT NULL CHECK (slot IN (1, 2)), expires_at INTEGER NOT NULL, used_at INTEGER
    )''')
    op.execute('''CREATE TABLE auth_session (
        token_hash TEXT PRIMARY KEY, member_id TEXT NOT NULL REFERENCES member(id) ON DELETE CASCADE,
        csrf_token TEXT NOT NULL, expires_at INTEGER NOT NULL
    )''')
    op.execute('''CREATE TABLE zone (
        id TEXT PRIMARY KEY, code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, position INTEGER NOT NULL
    )''')
    op.execute('''CREATE TABLE push_subscription (
        id TEXT PRIMARY KEY, member_id TEXT NOT NULL REFERENCES member(id) ON DELETE CASCADE,
        endpoint TEXT NOT NULL UNIQUE, p256dh TEXT NOT NULL, auth TEXT NOT NULL, last_test_at INTEGER
    )''')
    op.execute('''CREATE TABLE auth_attempt (
        bucket TEXT NOT NULL, window INTEGER NOT NULL, count INTEGER NOT NULL,
        PRIMARY KEY(bucket, window)
    )''')


def downgrade():
    for table in ('auth_attempt', 'push_subscription', 'zone', 'auth_session', 'invite', 'member', 'household'):
        op.drop_table(table)

