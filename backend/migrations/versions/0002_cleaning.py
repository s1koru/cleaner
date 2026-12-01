from alembic import op

revision = '0002_cleaning'
down_revision = '0001_household'


def upgrade():
    op.execute("""CREATE TABLE task_template (
        code TEXT PRIMARY KEY, zone_id TEXT NOT NULL REFERENCES zone(id),
        title TEXT NOT NULL, minutes INTEGER NOT NULL CHECK (minutes > 0),
        cadence TEXT NOT NULL, steps TEXT NOT NULL, prerequisite TEXT REFERENCES task_template(code)
    )""")
    op.execute("""CREATE TABLE cleaning_session (
        id TEXT PRIMARY KEY, member_id TEXT NOT NULL REFERENCES member(id),
        status TEXT NOT NULL CHECK (status IN ('active', 'paused', 'finished')),
        started_at INTEGER NOT NULL, finished_at INTEGER, version INTEGER NOT NULL DEFAULT 1
    )""")
    op.execute("""CREATE UNIQUE INDEX one_open_session ON cleaning_session(member_id)
        WHERE status IN ('active', 'paused')""")
    op.execute("""CREATE TABLE task_instance (
        id TEXT PRIMARY KEY, household_id TEXT NOT NULL REFERENCES household(id),
        template_code TEXT NOT NULL REFERENCES task_template(code), plan_date TEXT NOT NULL,
        member_id TEXT REFERENCES member(id), session_id TEXT REFERENCES cleaning_session(id),
        title TEXT NOT NULL, minutes INTEGER NOT NULL CHECK (minutes > 0),
        steps TEXT NOT NULL, checked TEXT NOT NULL DEFAULT '[]',
        status TEXT NOT NULL DEFAULT 'planned' CHECK (status IN ('planned','active','completed','already_clean')),
        version INTEGER NOT NULL DEFAULT 1, closed_date TEXT,
        UNIQUE(household_id, template_code, plan_date)
    )""")
    op.execute('CREATE INDEX task_plan ON task_instance(household_id, plan_date)')
    op.execute("""CREATE UNIQUE INDEX one_active_task ON task_instance(session_id) WHERE status='active'""")
    op.execute("""CREATE TABLE time_interval (
        id TEXT PRIMARY KEY, session_id TEXT NOT NULL REFERENCES cleaning_session(id),
        task_id TEXT NOT NULL REFERENCES task_instance(id), started_at INTEGER NOT NULL, ended_at INTEGER,
        discarded INTEGER NOT NULL DEFAULT 0, CHECK (ended_at IS NULL OR ended_at >= started_at)
    )""")
    op.execute('CREATE UNIQUE INDEX one_open_interval ON time_interval(session_id) WHERE ended_at IS NULL')
    op.execute("""CREATE TABLE points_entry (
        task_id TEXT PRIMARY KEY REFERENCES task_instance(id), member_id TEXT NOT NULL REFERENCES member(id),
        points INTEGER NOT NULL CHECK (points > 0), earned_date TEXT NOT NULL
    )""")
    op.execute("""CREATE TABLE command_receipt (
        member_id TEXT NOT NULL REFERENCES member(id), key TEXT NOT NULL, fingerprint TEXT NOT NULL,
        response TEXT NOT NULL, PRIMARY KEY (member_id, key)
    )""")


def downgrade():
    for name in ('command_receipt', 'points_entry', 'time_interval', 'task_instance',
                 'cleaning_session', 'task_template'):
        op.drop_table(name)

