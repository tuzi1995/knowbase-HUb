"""Additive SQLite matrix work-data version migration. No import-time writes."""
from sqlalchemy import inspect


def upgrade(engine):
    """Apply to a stopped instance or an isolated copy, in one transaction."""
    if engine.dialect.name != 'sqlite':
        raise ValueError('Matrix work-data migration requires SQLite')
    with engine.connect() as connection:
        connection.exec_driver_sql('BEGIN IMMEDIATE')
        try:
            columns = {column['name'] for column in inspect(connection).get_columns('product_matrix')}
            if 'matrix_version' not in columns:
                connection.exec_driver_sql(
                    'ALTER TABLE product_matrix ADD COLUMN matrix_version INTEGER NOT NULL DEFAULT 1')
            # Keep per-cell history even when a sync deletes and recreates rows.
            connection.exec_driver_sql('''CREATE TABLE IF NOT EXISTS matrix_cell_revision (
                question_wiki_id TEXT NOT NULL, product_name TEXT NOT NULL,
                version INTEGER NOT NULL, PRIMARY KEY(question_wiki_id, product_name))''')
            connection.exec_driver_sql('''INSERT INTO matrix_cell_revision(question_wiki_id,product_name,version)
                SELECT question_wiki_id, product_name, matrix_version FROM product_matrix WHERE 1
                ON CONFLICT(question_wiki_id,product_name) DO UPDATE
                SET version=MAX(matrix_cell_revision.version,excluded.version)''')
            connection.exec_driver_sql('''CREATE TRIGGER IF NOT EXISTS matrix_version_on_insert
                AFTER INSERT ON product_matrix BEGIN
                    INSERT INTO matrix_cell_revision VALUES(NEW.question_wiki_id,NEW.product_name,NEW.matrix_version)
                    ON CONFLICT(question_wiki_id,product_name) DO UPDATE
                    SET version=MAX(matrix_cell_revision.version+1,excluded.version);
                    UPDATE product_matrix SET matrix_version=(SELECT version FROM matrix_cell_revision
                        WHERE question_wiki_id=NEW.question_wiki_id AND product_name=NEW.product_name)
                    WHERE id=NEW.id AND matrix_version < (SELECT version FROM matrix_cell_revision
                        WHERE question_wiki_id=NEW.question_wiki_id AND product_name=NEW.product_name);
                END''')
            connection.exec_driver_sql('''CREATE TRIGGER IF NOT EXISTS matrix_version_on_update
                AFTER UPDATE ON product_matrix
                WHEN NEW.matrix_version <= OLD.matrix_version
                BEGIN
                    UPDATE product_matrix SET matrix_version = OLD.matrix_version + 1
                    WHERE id = NEW.id;
                END''')
            connection.exec_driver_sql('''CREATE TRIGGER IF NOT EXISTS matrix_revision_after_update
                AFTER UPDATE ON product_matrix BEGIN
                    INSERT INTO matrix_cell_revision VALUES(NEW.question_wiki_id,NEW.product_name,NEW.matrix_version)
                    ON CONFLICT(question_wiki_id,product_name) DO UPDATE
                    SET version=MAX(matrix_cell_revision.version,excluded.version);
                END''')
            connection.commit()
        except Exception:
            connection.rollback()
            raise


def validate(engine):
    """Fail closed for an unmigrated multi-account instance, without writes."""
    required_triggers = {
        'matrix_version_on_insert', 'matrix_version_on_update', 'matrix_revision_after_update',
    }
    with engine.connect() as connection:
        inspector = inspect(connection)
        tables = set(inspector.get_table_names())
        columns = {column['name'] for column in inspector.get_columns('product_matrix')} if 'product_matrix' in tables else set()
        triggers = {row[0] for row in connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='trigger'")}
        if ('matrix_version' not in columns or 'matrix_cell_revision' not in tables
                or not required_triggers.issubset(triggers)):
            raise RuntimeError('Matrix version migration is required before enabling multi-account mode')


if __name__ == '__main__':
    import argparse
    from pathlib import Path
    import sqlite3
    from sqlalchemy import create_engine

    parser = argparse.ArgumentParser(description='Migrate an explicitly selected offline SQLite matrix database')
    parser.add_argument('--sqlite-path', required=True)
    parser.add_argument('--backup-path', required=True)
    args = parser.parse_args()
    source, backup = Path(args.sqlite_path).expanduser().resolve(), Path(args.backup_path).expanduser().resolve()
    if not source.is_file() or source == backup or backup.exists():
        parser.error('Source must exist and backup must be a different, new file')
    backup.parent.mkdir(parents=True, exist_ok=True)
    # SQLite backup includes committed WAL pages. Verify the copy before DDL.
    with sqlite3.connect(source.as_uri() + '?mode=rw', uri=True) as original:
        with sqlite3.connect(backup) as target:
            original.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('SQLite backup integrity check failed')
    engine = create_engine('sqlite:///' + source.as_posix())
    try:
        upgrade(engine)
    finally:
        engine.dispose()
    print('Matrix version migration completed. Backup saved to', backup)
