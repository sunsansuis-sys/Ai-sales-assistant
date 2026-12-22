"""Forward-only schema migrations. Restore a verified backup for a destructive rollback."""
from sqlalchemy import inspect, text
from app.models.database import Base, get_engine
from app.models import agent, ai_chat, chat, ecommerce, job, media, student, student_report_binding, telemetry, user
from app.services import governance, schema_sync


def baseline(conn):
    Base.metadata.create_all(conn)
    for table, missing in (('raw_chats',schema_sync.get_missing_raw_chat_columns),
                           ('materials',schema_sync.get_missing_material_columns),
                           ('students',schema_sync.get_missing_student_columns)):
        columns = {c['name'] for c in inspect(conn).get_columns(table)}
        for name, sqltype in missing(columns):
            conn.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {sqltype}'))
    conn.execute(text('CREATE INDEX IF NOT EXISTS ix_raw_chats_msg_server_id ON raw_chats(msg_server_id)'))
    if 'owner_id' not in {c['name'] for c in inspect(conn).get_columns('ai_chat_conversations')}:
        conn.execute(text('ALTER TABLE ai_chat_conversations ADD COLUMN owner_id INTEGER'))


def releases(conn):
    conn.execute(text("""CREATE TABLE deployment_history (
        id VARCHAR(32) PRIMARY KEY, started_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
        fingerprint VARCHAR(64) NOT NULL, manifest TEXT NOT NULL
    )"""))


def knowledge_changes(conn):
    from uuid import uuid4
    conn.execute(text('CREATE TABLE knowledge_epoch (id INTEGER PRIMARY KEY, generation VARCHAR(32) NOT NULL)'))
    conn.execute(text('INSERT INTO knowledge_epoch VALUES (1,:value)'), {'value':uuid4().hex})
    postgres=conn.dialect.name=='postgresql'
    if postgres:
        conn.execute(text("""CREATE FUNCTION bump_knowledge() RETURNS trigger AS $$
            BEGIN UPDATE knowledge_epoch SET generation=md5(random()::text || clock_timestamp()::text)
            WHERE id=1; RETURN NULL; END $$ LANGUAGE plpgsql"""))
    for table in ('knowledge_chunks','knowledge_articles'):
        if postgres:
            conn.execute(text(f"""CREATE TRIGGER change_{table} AFTER INSERT OR UPDATE OR DELETE OR TRUNCATE
                ON {table} FOR EACH STATEMENT EXECUTE FUNCTION bump_knowledge()"""))
        else:
            for action in ('INSERT','UPDATE','DELETE'):
                conn.execute(text(f"""CREATE TRIGGER change_{table}_{action} AFTER {action} ON {table}
                   BEGIN UPDATE knowledge_epoch SET generation=hex(randomblob(16)) WHERE id=1; END"""))
    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_article_scope ON knowledge_articles(source_session_id)"))


def standards(conn):
    from app.models.standard import Standard, StandardQuestion
    for model in (Standard, StandardQuestion):
        model.__table__.create(conn, checkfirst=True)


STEPS = (('001_baseline', baseline), ('002_releases', releases), ('003_knowledge_epoch', knowledge_changes),
         ('004_business_standards', standards))


def versions(conn):
    return list(conn.scalars(text('SELECT revision FROM schema_versions ORDER BY revision')))


def upgrade(engine):
    with engine.begin() as conn:
        if conn.dialect.name == 'postgresql':
            conn.execute(text('SELECT pg_advisory_xact_lock(84672141)'))
            conn.execute(text('CREATE EXTENSION IF NOT EXISTS vector'))
        else:
            conn.exec_driver_sql('BEGIN IMMEDIATE')
        conn.execute(text("""CREATE TABLE IF NOT EXISTS schema_versions (
           revision VARCHAR(64) PRIMARY KEY, applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP NOT NULL)"""))
        done = versions(conn)
        if done != [name for name,_ in STEPS[:len(done)]] or len(done)>len(STEPS):
            raise RuntimeError('Unsupported migration history')
        for name, apply in STEPS[len(done):]:
            apply(conn)
            conn.execute(text('INSERT INTO schema_versions (revision) VALUES (:v)'),{'v':name})
        # Refuse to mark a partial legacy schema ready.
        inspector = inspect(conn)
        for table in Base.metadata.sorted_tables:
            missing = set(table.columns.keys()) - {c['name'] for c in inspector.get_columns(table.name)}
            if missing:
                raise RuntimeError(f'Incomplete table {table.name}: {sorted(missing)}')
        return versions(conn)


if __name__ == '__main__':
    print('Schema ready:', upgrade(get_engine()))
