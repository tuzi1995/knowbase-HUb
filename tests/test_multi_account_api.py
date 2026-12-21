import sqlite3

import pytest
from werkzeug.security import generate_password_hash

import account_store
import server


ORIGIN = {'Origin': 'http://localhost'}


@pytest.fixture
def accounts(monkeypatch):
    monkeypatch.setitem(server.app.config, 'MULTI_ACCOUNT_ENABLED', True)
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', False)
    monkeypatch.setitem(server.app.config, 'TESTING', True)
    with server.app.app_context():
        server.db.create_all()
        with sqlite3.connect(server._DB_PATH) as connection:
            saved_users = connection.execute('SELECT id,username,password_hash FROM user').fetchall()
            for table in ('account_audit', 'account_permission', 'account_profile'):
                connection.execute(f'DROP TABLE IF EXISTS {table}')
        server.db.session.query(server.User).delete()
        server.db.session.add(server.User(username='admin', password_hash=generate_password_hash('admin-password')))
        server.db.session.commit()
    account_store.migrate(server._DB_PATH)
    admin = server.app.test_client()
    assert admin.post('/login', json={'username': 'admin', 'password': 'admin-password'}, headers=ORIGIN).status_code == 200
    yield admin
    # Legacy test classes share the synthetic app and expect their original
    # credentials even when this module is selected first.
    with sqlite3.connect(server._DB_PATH) as connection:
        for table in ('account_audit', 'account_permission', 'account_profile'):
            connection.execute('DELETE FROM ' + table)
        connection.execute('DELETE FROM user')
        connection.executemany('INSERT INTO user(id,username,password_hash) VALUES(?,?,?)',saved_users)


def test_account_management_and_permissions_are_enforced(accounts):
    created = accounts.post('/api/accounts', json={'username': 'alice'}, headers=ORIGIN)
    assert created.status_code == 201
    user_id = created.json['user_id']
    member = server.app.test_client()
    assert member.post('/login', json={'username': 'alice', 'password': created.json['temporary_password']}, headers=ORIGIN).status_code == 200
    assert member.get('/api/accounts').status_code == 403
    assert member.get('/api/kb/data').status_code == 403
    assert member.post('/api/kb/delete', json={'ids': ['x']}, headers=ORIGIN).status_code == 403
    assert accounts.patch(f'/api/accounts/{user_id}', json={'permissions': [{'module': 'knowledge_base', 'action': 'view'}]}, headers=ORIGIN).status_code == 200
    assert member.get('/api/status').json['permissions'] == [{'module': 'knowledge_base', 'action': 'view'}]
    assert member.get('/api/matrix/data').status_code == 403
    assert accounts.patch(f'/api/accounts/{user_id}', json={'active': False}, headers=ORIGIN).status_code == 200
    assert member.get('/api/status').status_code == 401


def test_password_reset_invalidates_old_session_and_origin_is_required(accounts):
    assert accounts.post('/api/accounts', json={'username': 'bad'}).status_code == 403
    created = accounts.post('/api/accounts', json={'username': 'bob'}, headers=ORIGIN).json
    member = server.app.test_client()
    assert member.post('/login', json={'username': 'bob', 'password': created['temporary_password']}, headers=ORIGIN).status_code == 200
    reset = accounts.post(f"/api/accounts/{created['user_id']}/reset-password", headers=ORIGIN)
    assert reset.status_code == 200
    assert member.get('/api/status').status_code == 401
    assert member.post('/login', json={'username': 'bob', 'password': reset.json['temporary_password']}, headers=ORIGIN).status_code == 200


def test_owner_uses_same_version_guards_and_legacy_paths_are_closed(accounts):
    for path in ('/api/kb/import', '/api/kb/item', '/api/smart_mapping/submit', '/api/matrix/sync'):
        assert accounts.post(path, json={}, headers=ORIGIN).status_code == 409
    for path, payload in [
        ('/api/kb/update', {'question_wiki_id': 'KB-001'}),
        ('/api/matrix/update', {'question_wiki_id': 'KB-001', 'product_name': 'Model A', 'is_configured': True}),
        ('/api/matrix/batch_update', {'question_wiki_ids': ['KB-001'], 'product_name': 'Model A', 'is_configured': True}),
        ('/api/matrix/submit_changes', {'operation_id': 'test-op', 'changes': [{'question_wiki_id': 'KB-001'}]}),
    ]:
        response = accounts.post(path, json=payload, headers=ORIGIN)
        assert response.status_code == 400, (path, response.status_code, response.get_json())


def member_client(admin, name, permissions):
    account = admin.post('/api/accounts', json={'username': name}, headers=ORIGIN).json
    client = server.app.test_client()
    assert client.post('/login', json={'username': name, 'password': account['temporary_password']}, headers=ORIGIN).status_code == 200
    def grant(keys):
        values = [dict(zip(('module', 'action'), key.split('.'))) for key in keys.split()]
        assert admin.patch('/api/accounts/' + str(account['user_id']), json={'permissions': values}, headers=ORIGIN).status_code == 200
    grant(permissions)
    return client, grant


def test_policy_covers_actual_routes_and_denies_ungranted_business_actions(accounts, monkeypatch):
    import account_policy
    actual = {(method, rule.rule): rule.endpoint for rule in server.app.url_map.iter_rules()
              for method in rule.methods - {'HEAD', 'OPTIONS'}}
    assert set(actual) == set(account_policy.ROUTES)
    member, grant = member_client(accounts, 'unassigned', '')
    import re
    for (method, rule), endpoint in actual.items():
        if account_policy.ROUTES[method, rule] in ('public', 'session', 'service'):
            continue
        monkeypatch.setitem(server.app.view_functions, endpoint, lambda **kw: pytest.fail('denied action dispatched'))
        path = re.sub('<uuid:[^>]+>', '00000000-0000-0000-0000-000000000001', rule)
        path = re.sub('<[^>]+>', '1', path)
        res = member.open(path, method=method, headers=ORIGIN, json={})
        assert res.status_code == 403, (method, path, res.status_code)
    assert server.app.test_client().get('/api/kb/data').status_code == 401


def test_separate_grants_and_revocation(accounts, monkeypatch):
    member, grant = member_client(accounts, 'separate', 'knowledge_base.view knowledge_base.create')
    monkeypatch.setitem(server.app.view_functions, 'update_kb_item', lambda: server.jsonify(success=True))
    assert member.post('/api/kb/update', json={}, headers=ORIGIN).status_code == 200
    assert member.post('/api/kb/update', json={'question_wiki_id':'K'}, headers=ORIGIN).status_code == 403
    grant('knowledge_base.view knowledge_base.edit')
    assert member.post('/api/kb/update', json={}, headers=ORIGIN).status_code == 403
    assert member.post('/api/kb/update', json={'question_wiki_id':'K'}, headers=ORIGIN).status_code == 200
    assert member.get('/api/kb/export').status_code == 403
    assert member.get('/api/kb/modifications').status_code == 403
    grant('')
    assert member.post('/api/kb/update', json={'question_wiki_id':'K'}, headers=ORIGIN).status_code == 403


def test_authorized_accounts_read_the_same_shared_dataset(accounts, monkeypatch):
    created = accounts.post('/api/accounts', json={'username': 'shared-reader'}, headers=ORIGIN).json
    user_id = created['user_id']
    assert accounts.patch(
        f'/api/accounts/{user_id}',
        json={'permissions': [{'module': 'knowledge_base', 'action': 'view'}]},
        headers=ORIGIN,
    ).status_code == 200

    # The route guard makes the same shared read available to both identities.
    # A deterministic stub avoids external databases and verifies there is no
    # account-specific query parameter or private copy in the read contract.
    shared = {'success': True, 'data': [{'question_wiki_id': 'KB-SHARED'}]}
    monkeypatch.setitem(server.app.view_functions, 'get_kb_data', lambda: server.jsonify(shared))

    member = server.app.test_client()
    assert member.post('/login', json={'username': 'shared-reader', 'password': created['temporary_password']}, headers=ORIGIN).status_code == 200
    owner_data = accounts.get('/api/kb/data').get_json()
    member_data = member.get('/api/kb/data').get_json()
    assert owner_data == member_data == shared
    assert 'user_id' not in member_data and 'owner_id' not in member_data


def test_test_database_is_outside_application_instance_directory(accounts):
    from pathlib import Path

    assert not Path(server._DB_PATH).is_relative_to(Path(server._INSTANCE_DIR).resolve())


def test_direct_write_handler_requires_a_version_in_multi_account_mode(accounts):
    with server.app.test_request_context('/api/kb/update', method='POST', json={'question_wiki_id': 'KB-001'}):
        server.app.preprocess_request()
        response, status = server.update_kb_item.__wrapped__()
        assert status == 400
        assert 'base_version' in response.get_json()['message']


def test_existing_accounts_are_not_touched_when_migration_has_no_admin(tmp_path):
    path = tmp_path / 'accounts.sqlite'
    with sqlite3.connect(path) as connection:
        connection.execute('CREATE TABLE user (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL)')
        connection.execute("INSERT INTO user VALUES (1, 'someone', 'hash')")
    with pytest.raises(ValueError):
        account_store.migrate(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute('SELECT username FROM user').fetchall() == [('someone',)]
        assert connection.execute("SELECT name FROM sqlite_master WHERE name='account_profile'").fetchall() == []


def test_mutations_require_matching_origin_scheme(accounts):
    response = accounts.post('/api/accounts', json={'username': 'eve'},
                             headers={'Origin': 'https://localhost'})
    assert response.status_code == 403
    response = accounts.post('/api/accounts', json={'username': 'eve'},
                             headers={'Origin': 'http://localhost/path'})
    assert response.status_code == 403


def test_malformed_permission_values_are_rejected(accounts):
    created = accounts.post('/api/accounts', json={'username': 'eve'}, headers=ORIGIN).json
    response = accounts.patch(f"/api/accounts/{created['user_id']}",
                              json={'permissions': [{'module': [], 'action': 'view'}]}, headers=ORIGIN)
    assert response.status_code == 400


def test_clone_ownership_revision_and_revoked_worker(accounts):
    member, grant = member_client(accounts, 'reviewer', 'new_product_entry.view new_product_entry.edit new_product_entry.review')
    with server.app.app_context():
        server.MatrixCloneReviewBatch.query.delete()
        server.MatrixCloneReviewItem.query.delete()
        server.ProductMatrix.query.delete()
        server.db.session.add(server.ProductMatrix(question_wiki_id='Q',product_name='A',is_configured=True,
            question_content='q',answer_content='a'))
        server.db.session.add(server.MatrixCloneReviewBatch(batch_id='test',operation_id='review',created_by='reviewer',
            source_mode='model',source_value='A',target_models_json='["B"]',status='reviewing'))
        server.db.session.add(server.MatrixCloneReviewItem(item_id='test-item',batch_id='test',question_wiki_id='Q',
            source_model='A',target_model='B',question='q',answer='a',detection_status='scanned',
            knowledge_revision=server._clone_review_revision('q','a')))
        server.db.session.commit()
        server._set_matrix_clone_progress('review', phase='检查差异')
    path = '/api/matrix/clone-review/test'
    assert accounts.get(path).status_code == 404
    assert accounts.get('/api/matrix/clone_config/progress/review').status_code == 404
    assert accounts.get('/api/matrix/clone-review-batches').json['batches'] == []
    detail = member.get(path)
    assert detail.status_code == 200,detail.json
    revision = detail.json['revision']
    decision = '/api/matrix/clone-review/items/test-item/decision'
    headers = dict(ORIGIN, **{'If-Match':revision})
    assert accounts.post(decision,json={'decision':'keep'},headers=headers).status_code == 404
    result = member.post(decision,json={'decision':'keep'},headers=headers)
    assert result.status_code == 200, result.json
    assert member.post(decision,json={'decision':'defer'},headers=headers).status_code == 409
    assert member.get(path).json['revision'] != revision
    grant('new_product_entry.view')
    server._run_incremental_clone_review_batch('test', {}, actor='reviewer')
    with server.app.app_context():
        batch = server.db.session.get(server.MatrixCloneReviewBatch, 'test')
        assert batch.status == 'partial_failed' and '撤销' in batch.error_message
        assert server.db.session.get(server.MatrixCloneReviewItem, 'test-item').decision == 'keep'


def test_clone_worker_lock_is_visible_across_processes(accounts):
    import subprocess
    import sys
    from types import SimpleNamespace
    batch = SimpleNamespace(batch_id='process-lock', status='scanning')
    with server.app.app_context():
        assert server._claim_matrix_clone_scan(batch.batch_id)
        try:
            source = """
import fcntl, sys
with open(sys.argv[1], 'a') as lock:
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError: print('busy')
    else: print('free')
"""
            output = subprocess.check_output([sys.executable, '-c', source, server._clone_task_lock_path(batch.batch_id)], text=True)
            assert output.strip() == 'busy'
            assert server._matrix_clone_scan_is_active(batch)
        finally:
            server._release_matrix_clone_scan(batch.batch_id)
        assert not server._matrix_clone_scan_is_active(batch)
        assert subprocess.check_output([sys.executable, '-c', source, server._clone_task_lock_path(batch.batch_id)], text=True).strip() == 'free'


def test_wsgi_multi_account_import_rejects_unmigrated_database(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path
    database = tmp_path / 'unmigrated.db'
    with sqlite3.connect(database) as connection:
        connection.execute('CREATE TABLE user(id INTEGER PRIMARY KEY,username TEXT,password_hash TEXT)')
        connection.execute("INSERT INTO user VALUES(1,'admin','synthetic')")
    before = database.read_bytes()
    env = {k:v for k,v in os.environ.items() if not k.startswith(('KMATRIX_', 'PYTEST_'))}
    env.update(KMATRIX_MULTI_ACCOUNT_ENABLED='1', KMATRIX_SQLITE_PATH=str(database),
               KMATRIX_INSTANCE_DIR=str(tmp_path), KMATRIX_SECRET_KEY='synthetic-session-key-at-least-thirty-two-chars',
               KMATRIX_TESTING='1')
    result = subprocess.run([sys.executable,'-c','import server'], cwd=Path(server.__file__).parent,
                            env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode != 0
    assert '账号数据库尚未完成迁移' in result.stderr
    assert database.read_bytes() == before


def test_delete_member_invalidates_session_and_cannot_delete_owner(accounts):
    created = accounts.post('/api/accounts', json={'username': 'deleted-user'}, headers=ORIGIN).json
    target = created['user_id']
    member = server.app.test_client()
    password = created['temporary_password']
    assert member.post('/login', json={'username': 'deleted-user', 'password': password}, headers=ORIGIN).status_code == 200
    assert member.delete(f'/api/accounts/{target}', headers=ORIGIN).status_code == 403
    assert accounts.delete(f'/api/accounts/{target}').status_code == 403
    owner_id = next(row['id'] for row in accounts.get('/api/accounts').json['accounts'] if row['role'] == 'owner')
    assert accounts.delete(f'/api/accounts/{owner_id}', headers=ORIGIN).status_code == 400
    assert accounts.delete(f'/api/accounts/{target}', headers=ORIGIN).status_code == 200
    assert member.get('/api/status').status_code == 401
    assert member.post('/login', json={'username': 'deleted-user', 'password': password}, headers=ORIGIN).status_code == 401
    assert accounts.get(f'/api/accounts/{target}').status_code == 404
    assert accounts.patch(f'/api/accounts/{target}', json={'active': True}, headers=ORIGIN).status_code == 400
    assert target not in [row['id'] for row in accounts.get('/api/accounts').json['accounts']]
    assert any(row['action'] == 'delete' and row['target'] == 'deleted-user' for row in accounts.get('/api/account-audit').json['entries'])
