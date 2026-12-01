from alembic import op

from backend.app.services.catalog import seed_templates

revision = '0004_cleaning_preferences'
down_revision = '0003_offline_sessions'


def upgrade():
    op.execute("""CREATE TABLE point_spend (
        id TEXT PRIMARY KEY, member_id TEXT NOT NULL REFERENCES member(id),
        kind TEXT NOT NULL CHECK (kind IN ('transfer', 'skip_day')),
        points INTEGER NOT NULL CHECK (points > 0), day TEXT NOT NULL,
        task_id TEXT REFERENCES task_instance(id),
        CHECK ((kind='transfer' AND task_id IS NOT NULL) OR (kind='skip_day' AND task_id IS NULL))
    )""")
    op.execute("""CREATE UNIQUE INDEX one_paid_skip_per_day ON point_spend(member_id, day)
        WHERE kind='skip_day'""")
    seed_templates(op.get_bind(), update=True)
    op.execute("UPDATE task_template SET cadence='retired' WHERE code IN ('vacuum','dry')")
    op.execute("""UPDATE task_instance SET
        title=(SELECT title FROM task_template WHERE code=task_instance.template_code),
        minutes=(SELECT minutes FROM task_template WHERE code=task_instance.template_code),
        steps=(SELECT steps FROM task_template WHERE code=task_instance.template_code),
        version=version+1
        WHERE status='planned' AND checked='[]' AND session_id IS NULL
          AND template_code IN ('table','kitchen-shelf','fridge','kitchen-floor','hall-floor','laundry','room-floor','dust')
          AND NOT EXISTS (SELECT 1 FROM time_interval WHERE task_id=task_instance.id)""")


def downgrade():
    raise NotImplementedError('Restore the pre-upgrade backup to revert the catalog and point spends.')
