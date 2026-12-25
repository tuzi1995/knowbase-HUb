"""Explicit production boundaries. Validation never initializes business data."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sqlite3

from runtime_safety import env_flag

PATH_VARIABLES = (
    'KMATRIX_BASE_DIR', 'KMATRIX_INSTANCE_DIR', 'KMATRIX_SQLITE_PATH',
    'KMATRIX_CONFIG_DIR', 'KMATRIX_BUSINESS_CONFIG_DIR', 'KMATRIX_AI_CONFIG_PATH',
    'KMATRIX_SCORING_CONFIG_PATH', 'KMATRIX_BACKUP_ROOT', 'KMATRIX_SECRET_KEY_FILE',
    'KMATRIX_PROMPT_DIR', 'KMATRIX_PROMPT_CACHE_DIR', 'KMATRIX_PROMPT_CENTER_DB_PATH',
)


def production_enabled():
    return env_flag('KMATRIX_PRODUCTION')


def production_path(name, code_dir):
    raw = str(os.environ.get(name) or '').strip()
    path = Path(raw).expanduser()
    root = Path(os.environ.get('KMATRIX_DATA_ROOT') or '').expanduser().resolve()
    if not raw or not path.is_absolute():
        raise RuntimeError(f'{name} must be an explicit absolute path in production')
    path = path.resolve()
    code = Path(code_dir).resolve()
    repository = code.parent
    if (not path.is_relative_to(root) or path.is_relative_to(repository)
            or repository.is_relative_to(path)):
        raise RuntimeError(f'{name} must stay inside the external data root and outside the code repository')
    return path


def require_existing_sqlite(path):
    path = Path(path)
    if not path.is_file():
        raise RuntimeError('KMATRIX_SQLITE_PATH must point to an existing populated SQLite database')
    try:
        with sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True) as connection:
            tables = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if 'user' not in tables or not connection.execute('SELECT 1 FROM user LIMIT 1').fetchone():
                raise ValueError('missing account data')
    except (sqlite3.Error, ValueError):
        raise RuntimeError('KMATRIX_SQLITE_PATH is invalid or has no existing account data') from None


def validate_local_database(config):
    if not production_enabled():
        return config
    if not isinstance(config, dict) or any(config.get(k) in (None, '') for k in
                                           ('host', 'port', 'database', 'user', 'password')):
        raise RuntimeError('Production local_db configuration is incomplete')
    expected = [str(os.environ.get('KMATRIX_EXPECTED_PG_' + key) or '').strip()
                for key in ('HOST', 'PORT', 'DATABASE')]
    actual = [str(config[k]).strip() for k in ('host', 'port', 'database')]
    if (not all(expected) or expected != actual
            or actual[0] not in {'127.0.0.1', 'localhost', '::1'}):
        raise RuntimeError('Production local_db does not match the confirmed local PostgreSQL target')
    return config


def read_local_database(config_file):
    try:
        config = json.loads(Path(config_file).read_text(encoding='utf-8-sig'))
        return validate_local_database(config.get('local_db'))
    except (OSError, ValueError, AttributeError):
        raise RuntimeError('Production PostgreSQL configuration cannot be read') from None


def verify_postgres_target(config):
    """Read server identity in a read-only transaction. Do not run migrations."""
    import psycopg2
    validate_local_database(config)
    connection = None
    try:
        connection = psycopg2.connect(host=config['host'], port=config['port'],
                                      dbname=config['database'], user=config['user'],
                                      password=config['password'], connect_timeout=5)
        connection.set_session(readonly=True)
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database(), inet_server_port(), host(inet_server_addr())')
            database, port, address = cursor.fetchone()
        if (database != config['database'] or str(port) != str(config['port'])
                or address not in {'127.0.0.1', '::1'}):
            raise ValueError('unexpected PostgreSQL server identity')
    except Exception:
        raise RuntimeError('Production PostgreSQL target verification failed. No initialization was performed') from None
    finally:
        if connection is not None:
            connection.close()


def validate_production_environment(code_dir):
    if not production_enabled():
        return
    # Check the database first, before any key, folder or SQLAlchemy creation.
    sqlite_path = production_path('KMATRIX_SQLITE_PATH', code_dir)
    require_existing_sqlite(sqlite_path)
    raw_root = str(os.environ.get('KMATRIX_DATA_ROOT') or '').strip()
    if not raw_root or not Path(raw_root).is_absolute():
        raise RuntimeError('KMATRIX_DATA_ROOT must be an explicit absolute directory')
    private_ai = os.environ.get('ONE_PRIVATE_AI_KB_SERVER') == '1'
    paths = {}
    for name in PATH_VARIABLES:
        if name == 'KMATRIX_AI_CONFIG_PATH' and private_ai:
            raw = str(os.environ.get(name) or '').strip()
            value = Path(raw).expanduser()
            repository = Path(code_dir).resolve().parent
            if (not raw or not value.is_absolute() or value.resolve() != value
                    or value.is_symlink() or not value.is_file()
                    or value.stat().st_nlink != 1 or value.is_relative_to(repository)
                    or any(os.path.lexists(parent / '.git') for parent in value.parents)):
                raise RuntimeError('Private K-Matrix AI configuration must be an independent JSON file outside the repository')
            paths[name] = value
        else:
            paths[name] = production_path(name, code_dir)
    for name in ('KMATRIX_BASE_DIR', 'KMATRIX_INSTANCE_DIR', 'KMATRIX_CONFIG_DIR',
                 'KMATRIX_BUSINESS_CONFIG_DIR', 'KMATRIX_PROMPT_DIR'):
        if not paths[name].is_dir():
            raise RuntimeError(f'{name} directory is missing')
    for name in ('KMATRIX_AI_CONFIG_PATH', 'KMATRIX_SCORING_CONFIG_PATH'):
        try:
            value = json.loads(paths[name].read_text(encoding='utf-8-sig'))
            if not isinstance(value, dict):
                raise ValueError()
            if name == 'KMATRIX_AI_CONFIG_PATH' and private_ai and any(
                    not isinstance(value.get(key), str) or not value[key].strip()
                    for key in ('base_url', 'api_key', 'model')):
                raise ValueError()
        except (OSError, ValueError):
            raise RuntimeError(f'{name} must be an existing JSON object') from None
    for filename in ('product_catalog.json', 'model_mappings.json', 'product_release_intents.json'):
        path = paths['KMATRIX_BUSINESS_CONFIG_DIR'] / filename
        if not path.resolve().is_relative_to(Path(os.environ['KMATRIX_DATA_ROOT']).resolve()):
            raise RuntimeError('Production business configuration escapes the external data root')
        try:
            value = json.loads(path.read_text(encoding='utf-8-sig'))
            if not isinstance(value, dict):
                raise ValueError()
        except (OSError, ValueError):
            raise RuntimeError('Production business configuration is missing or invalid') from None
    database_config = paths['KMATRIX_CONFIG_DIR'] / 'supabase_config_local.json'
    if not database_config.resolve().is_relative_to(Path(os.environ['KMATRIX_DATA_ROOT']).resolve()):
        raise RuntimeError('Production database configuration escapes the external data root')
    try:
        key = paths['KMATRIX_SECRET_KEY_FILE'].read_text(encoding='utf-8').strip()
    except OSError:
        key = ''
    if len(key) < 32 or os.environ.get('KMATRIX_SECRET_KEY'):
        raise RuntimeError('KMATRIX_SECRET_KEY_FILE must contain the existing session key. Inline overrides are disabled')
    allowed_hosts = {'127.0.0.1', '0.0.0.0'} if env_flag('KMATRIX_ALLOW_LAN_HTTP') else {'127.0.0.1'}
    if str(os.environ.get('KMATRIX_BACKEND_HOST')) not in allowed_hosts:
        raise RuntimeError('Production backend must bind to 127.0.0.1')
    static = Path(os.environ.get('KMATRIX_STATIC_DIR') or '').resolve()
    if static != (Path(code_dir) / 'link_viewer').resolve() or not static.is_dir():
        raise RuntimeError('KMATRIX_STATIC_DIR must point to the code link_viewer directory. Protected data cannot be served as static files')
    validate_local_database(read_local_database(database_config))
