"""Back up both stores and migrate an explicitly selected stopped instance."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import account_store
import matrix_versioning
import multi_account_readiness as readiness
from sqlalchemy import create_engine


def prepare(sqlite_path, pg_config, backup_dir, writes_stopped=False, check_only=False):
    source = Path(sqlite_path).expanduser().resolve()
    if not source.is_file():
        raise ValueError('SQLite source must exist')
    if check_only:
        readiness.validate_sqlite(source)
        readiness.validate_postgres(pg_config)
        return {'ready': True, 'read_only_check': True}
    if not writes_stopped:
        raise ValueError('Stop application writes and background jobs before migration, then pass --writes-stopped')
    backup = Path(backup_dir).expanduser().resolve()
    backup.mkdir(mode=0o700, parents=True, exist_ok=False)
    os.chmod(backup, 0o700)
    sqlite_copy, pg_copy = backup / 'before.sqlite', backup / 'before.pg'
    with sqlite3.connect(source.as_uri() + '?mode=ro', uri=True) as original:
        with sqlite3.connect(sqlite_copy) as target:
            original.backup(target)
            if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise RuntimeError('SQLite backup integrity check failed')
    env = dict(os.environ, PGPASSWORD=str(pg_config.get('password', '')))
    subprocess.run(['pg_dump', '-h', str(pg_config['host']), '-p', str(pg_config['port']),
                    '-U', pg_config['user'], '-d', pg_config['database'], '-Fc',
                    '--no-owner', '--no-acl', '-f', str(pg_copy)], env=env, check=True, capture_output=True)
    subprocess.run(['pg_restore', '--list', str(pg_copy)], check=True, capture_output=True)
    # Backups finish before either store is changed. Repeating is safe after a
    # partial migration. Launch checks reject incomplete migration.
    account_store.migrate(source)
    engine = create_engine('sqlite:///' + source.as_posix())
    try:
        matrix_versioning.upgrade(engine)
    finally:
        engine.dispose()
    import psycopg2
    with psycopg2.connect(**pg_config) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SET LOCAL lock_timeout = '10s'")
            for path in (Path(__file__).with_name('migrate_multi_account.sql'), readiness.MATRIX_SQL):
                sql = path.read_text(encoding='utf-8').strip()
                if not sql.startswith('BEGIN;') or not sql.endswith('COMMIT;'):
                    raise RuntimeError('Migration transaction wrappers changed')
                cursor.execute(sql[len('BEGIN;'):-len('COMMIT;')])
    readiness.validate_sqlite(source)
    readiness.validate_postgres(pg_config)
    result = {'ready': True, 'backup_directory': str(backup),
              'backup_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (sqlite_copy, pg_copy)}}
    (backup / 'migration-result.json').write_text(json.dumps(result, indent=2))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sqlite-path', required=True)
    parser.add_argument('--pg-config', required=True, help='JSON file containing local_db or PostgreSQL connection fields')
    parser.add_argument('--backup-dir')
    parser.add_argument('--writes-stopped', action='store_true')
    parser.add_argument('--check-only', action='store_true')
    args = parser.parse_args()
    if not args.check_only and not args.backup_dir:
        parser.error('--backup-dir is required for migration')
    config = json.loads(Path(args.pg_config).read_text(encoding='utf-8-sig'))
    print(json.dumps(prepare(args.sqlite_path, config.get('local_db', config), args.backup_dir,
                             args.writes_stopped, args.check_only), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
