"""Operator-run index build. Do not block API startup on existing large corpora."""
from sqlalchemy import text
from app.models.database import get_engine


def build(engine):
    if engine.dialect.name != 'postgresql':
        raise ValueError('HNSW requires PostgreSQL and pgvector')
    with engine.connect().execution_options(isolation_level='AUTOCOMMIT') as conn:
        for table in ('knowledge_chunks','knowledge_articles'):
            name = table+'_cosine_hnsw'
            conn.execute(text(f"""CREATE INDEX CONCURRENTLY IF NOT EXISTS {name}
                ON {table} USING hnsw (embedding vector_cosine_ops)
                WITH (m=16,ef_construction=64) WHERE embedding IS NOT NULL"""))
            valid = conn.scalar(text("""SELECT indisvalid FROM pg_index
                                        WHERE indexrelid=to_regclass(:name)"""), {'name':name})
            if not valid:
                raise RuntimeError('Invalid index '+name+'; inspect before rebuilding')
            conn.execute(text(f'ANALYZE {table}'))
            print('Ready:',name)


if __name__=='__main__':
    build(get_engine())
