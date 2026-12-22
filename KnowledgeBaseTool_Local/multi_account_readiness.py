"""Read-only launch checks shared by WSGI and migration tooling."""
from pathlib import Path
import re

MATRIX_SQL = Path(__file__).parent / '🗄️ 数据库/SQL脚本/20260911_preserve_kb_products_on_matrix_submit.sql'


def validate_sqlite(path):
    import account_store
    import matrix_versioning
    from sqlalchemy import create_engine
    account_store.validate_schema(path)
    engine = create_engine('sqlite:///' + Path(path).resolve().as_posix())
    try:
        matrix_versioning.validate(engine)
    finally:
        engine.dispose()


def validate_postgres(config):
    import psycopg2
    connection = psycopg2.connect(**config, connect_timeout=5)
    try:
        connection.set_session(readonly=True)
        with connection.cursor() as cursor:
            cursor.execute("SELECT column_name FROM information_schema.columns WHERE table_schema='public' AND table_name='kb_operation_receipt'")
            if not {'operation_id', 'actor', 'request_digest', 'result', 'created_at'}.issubset({r[0] for r in cursor}):
                raise RuntimeError('Multi-account PostgreSQL receipt migration is required')
            cursor.execute("SELECT prosrc FROM pg_proc WHERE oid=to_regprocedure('public.submit_matrix_changes_unified(text,text,text,jsonb)')")
            row = cursor.fetchone()
            expected = re.search(r'AS \$\$(.*?)\$\$;', MATRIX_SQL.read_text(encoding='utf-8'), re.S).group(1).strip()
            if not row or row[0].strip() != expected:
                raise RuntimeError('Multi-account matrix function migration is required')
            cursor.execute("SELECT enabled FROM public.release_migration_exit_switch WHERE switch_name='new_product_release'")
            if cursor.fetchone() != (True,):
                raise RuntimeError('Product release migration reconciliation must pass before multi-account launch')
            cursor.execute("SELECT count(*) FROM public.knowledge_base_v1 WHERE kb_scope='formal' AND (content_version IS NULL OR content_version < 1)")
            if cursor.fetchone()[0]:
                raise RuntimeError('Formal knowledge versions are incomplete')
    finally:
        connection.close()
