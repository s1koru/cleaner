from alembic import op

revision = '0007_planning'
down_revision = '0006_home_pilot'


def upgrade():
    op.execute('ALTER TABLE task_template ADD COLUMN version INTEGER NOT NULL DEFAULT 1')
    op.execute("""CREATE TABLE task_swap (
        id TEXT PRIMARY KEY, household_id TEXT NOT NULL REFERENCES household(id),
        proposer TEXT NOT NULL REFERENCES member(id), partner TEXT NOT NULL REFERENCES member(id),
        mine TEXT NOT NULL REFERENCES task_instance(id), theirs TEXT NOT NULL REFERENCES task_instance(id),
        mine_version INTEGER NOT NULL, theirs_version INTEGER NOT NULL, day TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','declined'))
    )""")
    op.execute("""CREATE TABLE timer_adjustment (
        id TEXT PRIMARY KEY, interval_id TEXT NOT NULL REFERENCES time_interval(id),
        previous_end INTEGER NOT NULL, adjusted_end INTEGER NOT NULL, recorded_at INTEGER NOT NULL
    )""")


def downgrade():
    op.drop_table('timer_adjustment')
    op.drop_table('task_swap')
    op.execute('ALTER TABLE task_template DROP COLUMN version')
