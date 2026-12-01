from alembic import op

revision = '0006_home_pilot'
down_revision = '0005_competition'

def upgrade():
    op.execute("""CREATE TABLE reward_terms (
        household_id TEXT NOT NULL REFERENCES household(id), code TEXT NOT NULL,
        title TEXT NOT NULL, points INTEGER CHECK(points>0), ceiling INTEGER CHECK(ceiling>0),
        version INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(household_id,code))""")
    op.execute("""CREATE TABLE reward_approval (
        household_id TEXT NOT NULL, code TEXT NOT NULL, member_id TEXT NOT NULL REFERENCES member(id),
        version INTEGER NOT NULL, PRIMARY KEY(household_id,code,member_id),
        FOREIGN KEY(household_id,code) REFERENCES reward_terms(household_id,code))""")
    op.execute("""CREATE TABLE redemption (
        id TEXT PRIMARY KEY, household_id TEXT NOT NULL REFERENCES household(id),
        code TEXT NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL,
        buyer_id TEXT NOT NULL REFERENCES member(id), recipient_id TEXT NOT NULL REFERENCES member(id),
        points INTEGER NOT NULL CHECK(points>0), ceiling INTEGER, terms_version INTEGER NOT NULL,
        bought_day TEXT NOT NULL, refunded_day TEXT, status TEXT NOT NULL,
        CHECK((status='cancelled')=(refunded_day IS NOT NULL)))""")
    op.execute("CREATE UNIQUE INDEX one_mel_item ON redemption(household_id,code) WHERE kind='mel'")
    op.execute("""CREATE TABLE task_photo (
        task_id TEXT NOT NULL REFERENCES task_instance(id), moment TEXT NOT NULL CHECK(moment IN ('before','after')),
        image BLOB NOT NULL, PRIMARY KEY(task_id,moment))""")
    op.execute("""CREATE TABLE reminder_delivery (
        subscription_id TEXT NOT NULL REFERENCES push_subscription(id) ON DELETE CASCADE,
        day TEXT NOT NULL, next_attempt INTEGER NOT NULL, done INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(subscription_id,day))""")
    op.execute("""CREATE TABLE home_chapter (
        household_id TEXT NOT NULL REFERENCES household(id), code TEXT NOT NULL,
        member_id TEXT NOT NULL REFERENCES member(id), PRIMARY KEY(household_id,code))""")
    for code, condition in (('window', "z.code='kitchen'"),
                            ('sofa', "t.template_code='tidy'"),
                            ('pantry', "t.template_code='pantry'")):
        op.execute(f"""INSERT INTO home_chapter(household_id,code,member_id)
            SELECT t.household_id,'{code}',p.member_id FROM points_entry p
            JOIN task_instance t ON t.id=p.task_id JOIN task_template u ON u.code=t.template_code
            JOIN zone z ON z.id=u.zone_id WHERE {condition}
            ORDER BY p.earned_date,p.rowid ON CONFLICT DO NOTHING""")


def downgrade():
    for table in ('home_chapter','reminder_delivery','task_photo','redemption','reward_approval','reward_terms'):
        op.drop_table(table)
