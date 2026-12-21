"""ONE-KM-004 production startup contracts using synthetic temporary data."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def test_production_import_rejects_missing_sqlite_without_creating_files(tmp_path):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(('KMATRIX_', 'KNOWBASE_HUB_', 'PYTEST_'))}
    missing = tmp_path / 'instance' / 'missing.db'
    env.update(KMATRIX_PRODUCTION='1', KMATRIX_DATA_ROOT=str(tmp_path),
               KMATRIX_SQLITE_PATH=str(missing), KMATRIX_INSTANCE_DIR=str(missing.parent),
               KMATRIX_BASE_DIR=str(tmp_path), KMATRIX_SECRET_KEY_FILE=str(tmp_path / 'secret_key'))
    result = subprocess.run([sys.executable, '-c', 'import server'], cwd=ROOT,
                            env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert 'KMATRIX_SQLITE_PATH' in result.stderr
    assert not missing.exists()
    assert not (tmp_path / 'secret_key').exists()


def test_parameter_checks_honor_explicit_config_without_legacy_fallback(tmp_path, monkeypatch):
    import json
    import parameter_check
    config = tmp_path / 'config'
    config.mkdir()
    (config / 'supabase_config_local.json').write_text(json.dumps({'local_db': {
        'host': '127.0.0.1', 'port': 5432, 'database': 'synthetic',
        'user': 'synthetic', 'password': 'synthetic-test-only'}}))
    monkeypatch.setenv('KMATRIX_CONFIG_DIR', str(config))
    assert parameter_check._load_local_database_config()['database'] == 'synthetic'
    (config / 'supabase_config_local.json').unlink()
    import pytest
    with pytest.raises(FileNotFoundError):
        parameter_check._load_local_database_config()


def test_external_production_runtime_reads_synthetic_data_and_never_initializes(tmp_path):
    import json
    import sqlite3
    from werkzeug.security import generate_password_hash
    import server
    data = tmp_path / 'protected-data'
    instance = data / 'instance'
    instance.mkdir(parents=True)
    (data / 'prompt').mkdir()
    database = instance / 'data.db'
    # Copy schema definitions only. No production rows or configuration are read.
    with sqlite3.connect(database) as connection:
        from sqlalchemy.schema import CreateTable
        from sqlalchemy.dialects.sqlite import dialect
        for table in server.db.metadata.sorted_tables:
            connection.execute(str(CreateTable(table).compile(dialect=dialect())))
        connection.execute('INSERT INTO user (id,username,password_hash) VALUES (1,?,?)',
                           ('synthetic', generate_password_hash('synthetic-test-only')))
    for filename in ('product_catalog.json', 'model_mappings.json', 'product_release_intents.json',
                     'ai_config.json', 'scoring_config.json'):
        (data / filename).write_text('{}')
    (data / 'supabase_config_local.json').write_text(json.dumps({'local_db': {
        'host': '127.0.0.1', 'port': 5432, 'database': 'synthetic',
        'user': 'synthetic', 'password': 'synthetic-test-only'}}))
    (instance / 'secret_key').write_text('synthetic-session-key-for-isolated-tests-only')
    (instance / 'storage' / 'synthetic').mkdir(parents=True)
    (instance / 'storage' / 'synthetic' / 'sample.txt').write_text('synthetic attachment')
    descriptor = data / 'toolhub-kmatrix.json'
    descriptor.write_text(json.dumps({'data_root': str(data), 'expected_pg': {
        'host': '127.0.0.1', 'port': 5432, 'database': 'synthetic'}}))
    sys.path.insert(0, str(ROOT.parents[1] / 'toolhub'))
    from runtime_profile import configure_services
    import windows_service
    prior = os.environ.get('TOOLHUB_KMATRIX_CONFIG')
    os.environ['TOOLHUB_KMATRIX_CONFIG'] = str(descriptor)
    try:
        service = configure_services([{'id': 'kb_server'}], str(ROOT.parents[1]), system='Windows')[0]
        clean = {k: v for k, v in os.environ.items()
                 if not k.startswith(('KMATRIX_', 'PYTEST_', 'KNOWBASE_HUB_'))}
        env = windows_service.service_environment('kb_server', ROOT, clean)
        assert service['env']['KMATRIX_SQLITE_PATH'] == env['KMATRIX_SQLITE_PATH']
    finally:
        if prior is None:
            os.environ.pop('TOOLHUB_KMATRIX_CONFIG', None)
        else:
            os.environ['TOOLHUB_KMATRIX_CONFIG'] = prior
    # Database connector is the sole fake system boundary. All path resolution,
    # Flask login, SQLAlchemy and file readers execute production code.
    source = r"""
import os
from pathlib import Path
import production_runtime
class Cursor:
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def execute(self, sql): assert sql.startswith('SELECT current_database()')
    def fetchone(self): return ('synthetic', 5432, '127.0.0.1')
class Connection:
    def set_session(self, **kw): assert kw == {'readonly': True}
    def cursor(self): return Cursor()
    def close(self): pass
import psycopg2
psycopg2.connect = lambda **kw: Connection()
import server, scoring_logic, prompt_runtime, parameter_check
root = Path(os.environ['KMATRIX_DATA_ROOT'])
server.init_db()
client = server.app.test_client()
assert client.get('/').status_code == 200
response = client.post('/login', json={'username': 'synthetic', 'password': 'synthetic-test-only'})
assert response.status_code in (200, 302)
with client.session_transaction() as session:
    assert session.get('_user_id') == '1'
assert Path(server.PRODUCT_CATALOG_FILE) == root / 'product_catalog.json'
assert Path(scoring_logic.AI_CONFIG_FILE) == root / 'ai_config.json'
assert server.app.secret_key == 'synthetic-session-key-for-isolated-tests-only'
assert Path(prompt_runtime.CACHE_DIR) == root / '.prompt_runtime_cache'
assert parameter_check._load_local_database_config()['database'] == 'synthetic'
assert server.get_supabase_client().storage_download('synthetic', 'sample.txt').content == b'synthetic attachment'
assert server._save_ai_prompts_to_prompt_folder({'ai_prompts': {'question': 'synthetic prompt'}})[0]
assert (root / 'prompt' / 'ai_question_prompt.txt').read_text() == 'synthetic prompt'
assert (root / 'backups' / 'prompt-history').is_dir()
assert not (root / 'instance' / 'admin_initial_password.txt').exists()
print('external-production-login-and-paths-ok')
"""
    before = database.read_bytes()
    key_before = (instance / 'secret_key').read_bytes()
    result = subprocess.run([sys.executable, '-c', source], cwd=ROOT, env=env,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'external-production-login-and-paths-ok' in result.stdout
    assert database.read_bytes() == before
    assert (instance / 'secret_key').read_bytes() == key_before
    env['KMATRIX_TESTING'] = '1'
    flagged = subprocess.run([sys.executable, '-c',
        'import server, os; assert server._DB_PATH == os.environ["KMATRIX_SQLITE_PATH"]'],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert flagged.returncode == 0, flagged.stderr
    env.pop('KMATRIX_TESTING')
    # A schema mismatch must stop startup without silently repairing the DB.
    with sqlite3.connect(database) as connection:
        connection.execute('DROP TABLE product_matrix')
    incomplete = database.read_bytes()
    result = subprocess.run([sys.executable, '-c', 'import server; server.init_db()'],
                            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode != 0
    assert 'No automatic migration was performed' in result.stderr
    assert database.read_bytes() == incomplete


def test_existing_empty_database_is_rejected_and_left_unchanged(tmp_path):
    import sqlite3
    import pytest
    from production_runtime import require_existing_sqlite
    path = tmp_path / 'empty.db'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE user (id INTEGER PRIMARY KEY)')
    before = path.read_bytes()
    with pytest.raises(RuntimeError, match='no existing account'):
        require_existing_sqlite(path)
    assert path.read_bytes() == before


def test_production_postgres_configuration_rejects_wrong_target(monkeypatch):
    import pytest
    from production_runtime import validate_local_database
    monkeypatch.setenv('KMATRIX_PRODUCTION', '1')
    monkeypatch.setenv('KMATRIX_EXPECTED_PG_HOST', '127.0.0.1')
    monkeypatch.setenv('KMATRIX_EXPECTED_PG_PORT', '5432')
    monkeypatch.setenv('KMATRIX_EXPECTED_PG_DATABASE', 'synthetic_expected')
    with pytest.raises(RuntimeError, match='confirmed local PostgreSQL target'):
        validate_local_database({'host': '127.0.0.1', 'port': 5432, 'database': 'wrong',
                                 'user': 'synthetic', 'password': 'synthetic-test-only'})


def test_production_postgres_verifies_server_identity_without_exposing_errors(monkeypatch):
    import pytest
    import psycopg2
    from production_runtime import verify_postgres_target
    monkeypatch.setenv('KMATRIX_PRODUCTION', '1')
    monkeypatch.setenv('KMATRIX_EXPECTED_PG_HOST', '127.0.0.1')
    monkeypatch.setenv('KMATRIX_EXPECTED_PG_PORT', '5432')
    monkeypatch.setenv('KMATRIX_EXPECTED_PG_DATABASE', 'synthetic')
    class Cursor:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def execute(self, sql): pass
        def fetchone(self): return ('wrong_database', 5432, '127.0.0.1')
    class Connection:
        closed = False
        def set_session(self, **kw): assert kw == {'readonly': True}
        def cursor(self): return Cursor()
        def close(self): self.closed = True
    connection = Connection()
    monkeypatch.setattr(psycopg2, 'connect', lambda **kw: connection)
    config = {'host': '127.0.0.1', 'port': 5432, 'database': 'synthetic',
              'user': 'synthetic', 'password': 'synthetic-test-only'}
    with pytest.raises(RuntimeError, match='target verification failed'):
        verify_postgres_target(config)
    assert connection.closed
    def fail(**kw):
        raise RuntimeError('synthetic-sensitive-driver-error')
    monkeypatch.setattr(psycopg2, 'connect', fail)
    with pytest.raises(RuntimeError) as error:
        verify_postgres_target(config)
    assert 'synthetic-sensitive-driver-error' not in str(error.value)


def test_production_sqlite_helpers_do_not_recreate_removed_database(monkeypatch, tmp_path):
    import pytest
    import sqlite3
    from sqlalchemy import create_engine
    import kb_v1_sync
    import knowledge_graph
    monkeypatch.setenv('KMATRIX_PRODUCTION', '1')
    path = tmp_path / 'removed.db'
    for connect in (kb_v1_sync._connect, knowledge_graph.connect_sqlite):
        with pytest.raises(sqlite3.OperationalError):
            connect(path)
        assert not path.exists()
    # Exercise the same SQLite URI mode used by Flask-SQLAlchemy.
    engine = create_engine('sqlite:///' + path.as_uri() + '?mode=rw&uri=true')
    from sqlalchemy.exc import OperationalError
    with pytest.raises(OperationalError):
        engine.connect()
    assert not path.exists()


def test_postgres_identity_against_temporary_local_server(tmp_path, monkeypatch):
    import shutil
    import socket
    import pytest
    from production_runtime import verify_postgres_target
    initdb = shutil.which('initdb')
    pg_ctl = shutil.which('pg_ctl')
    if not initdb or not pg_ctl:
        pytest.skip('PostgreSQL test binaries are unavailable')
    cluster = tmp_path / 'synthetic-postgres'
    subprocess.run([initdb, '-D', str(cluster), '-A', 'trust', '-U', 'synthetic',
                    '--no-locale', '-E', 'UTF8'], check=True, capture_output=True)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    started = False
    try:
        subprocess.run([pg_ctl, '-D', str(cluster), '-l', str(tmp_path / 'postgres.log'),
                        '-o', f"-h 127.0.0.1 -p {port} -k ''", '-w', 'start'],
                       check=True, capture_output=True, timeout=30)
        started = True
        monkeypatch.setenv('KMATRIX_PRODUCTION', '1')
        monkeypatch.setenv('KMATRIX_EXPECTED_PG_HOST', '127.0.0.1')
        monkeypatch.setenv('KMATRIX_EXPECTED_PG_PORT', str(port))
        monkeypatch.setenv('KMATRIX_EXPECTED_PG_DATABASE', 'postgres')
        verify_postgres_target({'host': '127.0.0.1', 'port': port, 'database': 'postgres',
                                'user': 'synthetic', 'password': 'synthetic-test-only'})
    finally:
        if started:
            subprocess.run([pg_ctl, '-D', str(cluster), '-m', 'fast', '-w', 'stop'],
                           check=True, capture_output=True, timeout=30)


def test_production_paths_reject_code_and_symlink_escape(tmp_path, monkeypatch):
    import pytest
    from production_runtime import production_path
    data = tmp_path / 'data'
    data.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (data / 'escape').symlink_to(outside, target_is_directory=True)
    monkeypatch.setenv('KMATRIX_DATA_ROOT', str(data))
    monkeypatch.setenv('KMATRIX_SQLITE_PATH', str(data / 'escape' / 'missing.db'))
    with pytest.raises(RuntimeError, match='external data root'):
        production_path('KMATRIX_SQLITE_PATH', ROOT)
    monkeypatch.setenv('KMATRIX_DATA_ROOT', str(ROOT))
    monkeypatch.setenv('KMATRIX_SQLITE_PATH', str(ROOT / 'instance' / 'data.db'))
    with pytest.raises(RuntimeError, match='outside the code repository'):
        production_path('KMATRIX_SQLITE_PATH', ROOT)


def test_missing_prompt_center_database_is_never_created(tmp_path, monkeypatch):
    import prompt_runtime
    import pytest
    missing = tmp_path / 'prompt-center.db'
    monkeypatch.setattr(prompt_runtime, 'DB_PATH', missing)
    with pytest.raises(prompt_runtime.PromptRuntimeError):
        prompt_runtime._read_local_published('synthetic.prompt')
    assert not missing.exists()
