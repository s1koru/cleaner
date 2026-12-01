from alembic import op

revision = '0005_competition'
down_revision = '0004_cleaning_preferences'


def upgrade():
    op.execute("""CREATE TABLE session_review (
        session_id TEXT PRIMARY KEY REFERENCES cleaning_session(id),
        reviewer_id TEXT NOT NULL REFERENCES member(id),
        rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
        comment TEXT NOT NULL, bonus_delta INTEGER NOT NULL CHECK (bonus_delta BETWEEN 0 AND 5)
    )""")
    op.execute("""CREATE TABLE daily_bonus (
        member_id TEXT NOT NULL REFERENCES member(id),
        day TEXT NOT NULL,
        points INTEGER NOT NULL CHECK (points BETWEEN 1 AND 5),
        PRIMARY KEY(member_id, day)
    )""")
    op.execute("""CREATE TABLE joint_session (
        id TEXT PRIMARY KEY,
        household_id TEXT NOT NULL REFERENCES household(id),
        started_at INTEGER NOT NULL, finished_at INTEGER
    )""")
    op.execute("""CREATE UNIQUE INDEX one_open_joint ON joint_session(household_id)
        WHERE finished_at IS NULL""")
    op.execute("""CREATE TABLE joint_participant (
        joint_id TEXT NOT NULL REFERENCES joint_session(id),
        member_id TEXT NOT NULL REFERENCES member(id),
        session_id TEXT NOT NULL UNIQUE REFERENCES cleaning_session(id),
        PRIMARY KEY(joint_id, member_id)
    )""")


def downgrade():
    for table in ('joint_participant', 'joint_session', 'daily_bonus', 'session_review'):
        op.drop_table(table)
