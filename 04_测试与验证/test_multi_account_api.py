import sqlite3

import pytest
from werkzeug.security import generate_password_hash

import account_store
import account_policy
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


def test_admin_sets_and_resets_member_password_without_previous_password(accounts):
    assert accounts.get('/api/accounts').json.get('supports_custom_password') is True
    credentials = {'username': 'editor', 'password': 'Abc123'}
    created = accounts.post('/api/accounts', json=credentials, headers=ORIGIN)
    assert created.status_code == 201
    assert set(created.json) == {'success', 'user_id'}
    reset = f"/api/accounts/{created.json['user_id']}/reset-password"
    member = server.app.test_client()
    assert member.post('/login', json=credentials, headers=ORIGIN).status_code == 200
    new = {'password': 'Def456'}
    assert member.post('/api/accounts', json={'username': 'other', **new}, headers=ORIGIN).status_code == 403
    assert member.post(reset, json=new, headers=ORIGIN).status_code == 403
    owner_id = next(row['id'] for row in accounts.get('/api/accounts').json['accounts'] if row['role'] == 'owner')
    assert accounts.post(f'/api/accounts/{owner_id}/reset-password', json=new, headers=ORIGIN).status_code == 400
    for invalid in ('', '12345', '      ', None, 123456, ['abcdef']):
        payload = {'password': invalid}
        assert accounts.post('/api/accounts', json={'username': 'invalid', **payload}, headers=ORIGIN).status_code == 400
        assert accounts.post(reset, json=payload, headers=ORIGIN).status_code == 400
    assert member.get('/api/status').status_code == 200
    response = accounts.post(reset, json=new, headers=ORIGIN)
    assert response.status_code == 200 and response.json == {'success': True}
    assert member.get('/api/status').status_code == 401
    assert member.post('/login', json=credentials, headers=ORIGIN).status_code == 401
    assert member.post('/login', json={**credentials, **new}, headers=ORIGIN).status_code == 200
    audit = accounts.get('/api/account-audit').get_data(as_text=True)
    assert credentials['password'] not in audit and new['password'] not in audit


def test_member_login_failure_has_same_guidance_for_disabled_and_wrong_password(accounts):
    credentials = {'username': 'qa_test', 'password': 'Abc123'}
    user_id = accounts.post('/api/accounts', json=credentials, headers=ORIGIN).json['user_id']
    member = server.app.test_client()
    wrong = member.post('/login', json={**credentials, 'password': 'wrong'}, headers=ORIGIN)
    assert accounts.patch(f'/api/accounts/{user_id}', json={'active': False}, headers=ORIGIN).status_code == 200
    disabled = member.post('/login', json=credentials, headers=ORIGIN)
    assert wrong.status_code == disabled.status_code == 401
    assert wrong.json == disabled.json
    assert '重置密码' in wrong.json['message']


def test_owner_uses_same_version_guards_and_legacy_paths_are_closed(accounts):
    for path in ('/api/kb/import', '/api/kb/item'):
        assert accounts.post(path, json={}, headers=ORIGIN).status_code == 409
    # The owner may synchronize a live matrix, so keep this test away from the
    # configured external store and verify only that the route is registered.
    assert account_policy.ROUTES[('POST', '/api/matrix/sync')] == 'matrix.sync'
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


def test_all_workbench_modules_can_be_granted_individually_and_revoked(accounts, monkeypatch):
    from pathlib import Path
    import re
    import account_policy
    catalog = accounts.get('/api/accounts').json
    modules = [m['key'] for m in catalog['modules']]
    html = (Path(server.__file__).parent / 'link_viewer/index.html').read_text()
    tabs = re.findall('id="tab-([A-Za-z]+)"', html)
    member, grant = member_client(accounts, 'workbench', '')
    mapping = member.get('/api/status').json['account_tabs']
    assert len(tabs) == len(modules) == 18
    assert [mapping[t] for t in tabs] == [key + '.view' for key in modules]
    assert set(modules) == set(catalog['available_permissions'])
    routes = {r.rule: r.endpoint for r in server.app.url_map.iter_rules()}
    # Replace only the underlying data handlers, retaining the session and permission checks.
    for rule in server.app.url_map.iter_rules():
        if not rule.rule.startswith('/api/') or rule.rule.startswith(('/api/accounts', '/api/status')):
            continue
        monkeypatch.setitem(server.app.view_functions, rule.endpoint, lambda **kwargs: server.jsonify(success=True))
    def call(method, path):
        assert path in routes
        path = re.sub('<uuid:[^>]+>', '00000000-0000-0000-0000-000000000001', path)
        path = re.sub('<[^>]+>', '1', path)
        return member.open(path, method=method, headers=ORIGIN, json={}).status_code
    for module in modules:
        # Clone ownership and version checks require real batches and have separate coverage.
        if module == 'new_product_entry':
            continue
        actions = catalog['available_permissions'][module]
        assert 'view' in actions
        grant(module + '.view')
        assert member.get('/api/accounts').status_code == 403
        for (method, path), policy in account_policy.ROUTES.items():
            if not policy.startswith(module + '.') or ' ' in policy:
                continue
            assert policy.split('.')[1] in actions
            assert call(method, path) == (200 if policy == module + '.view' else 403), path
        grant(' '.join(module + '.' + action for action in actions))
        for (method, path), policy in account_policy.ROUTES.items():
            if policy.startswith(module + '.') and ' ' not in policy:
                if path == '/api/matrix/sync':
                    assert account_policy.ROUTES[(method, path)] == 'matrix.sync'
                elif path == '/api/kb/import':
                    assert member.post(path, data={'mode': 'append'}, headers=ORIGIN).status_code == 200
                else:
                    response = call(method, path)
                    assert response == 200, path
    grant(' '.join(key + '.' + action for key, actions in catalog['available_permissions'].items() for action in actions))
    for path in ('/api/accounts', '/api/account-audit', '/api/ai/config', '/api/scoring/config'):
        assert member.get(path).status_code == 403
    for path in ('/api/kb/import', '/api/kb/import/mail/latest', '/api/smart_mapping/submit',
                 '/api/ai/config', '/api/smart_mapping/embedding/config'):
        assert call('POST', path) == 403
    assert call('GET', '/api/smart_mapping/embedding/config') == 403
    assert call('POST', '/api/kb/compare/commit') == 200
    assert call('POST', '/api/kb/activity-archives') == 200
    grant('modification_records.view modification_records.delete new_product_entry.view')
    for path in ('/api/archives', '/api/pending-records', '/api/quality/tasks', '/api/governance/data'):
        assert member.get(path).status_code == 403
    assert member.delete('/api/archives/1', headers=ORIGIN).status_code == 403
    grant('governance.delete')
    assert call('POST', '/api/governance/delete') == 403
    grant('')
    assert member.get('/api/governance/data').status_code == 403


def test_mapping_results_are_scoped_and_compare_requires_ids(accounts, monkeypatch):
    member, grant = member_client(accounts, 'mapper', 'smart_mapping.view')
    assert member.get('/api/smart_mapping/embedding/config').status_code == 403
    monkeypatch.setattr(server, '_SM_JOBS', {'own': {'username': 'mapper'}, 'other': {'username': 'other'}})
    monkeypatch.setattr(server, '_sm_cleanup', lambda: None)
    monkeypatch.setattr(server, '_sm_db_get_job', lambda job_id: server.SmartMappingJob(username='other'))
    for job in ('other', 'on-disk'):
        assert member.get('/api/smart_mapping/compare/status?job_id=' + job).status_code == 404
    assert member.get('/api/smart_mapping/compare/status?job_id=own').status_code == 200
    grant('kb_compare.view')
    assert member.get('/api/kb/data').status_code == 403
    for ids in ('', ',', ','.join(['K'] * 81)):
        assert member.get('/api/kb/compare/rows', query_string={'ids': ids}).status_code == 400


def test_manager_scope_and_admin_visibility(accounts):
    manager, grant = member_client(accounts, 'lead', 'accounts.manage knowledge_base.view knowledge_base.edit')
    other, _ = member_client(accounts, 'other-lead', 'accounts.manage')
    assert manager.get('/api/status').json['can_manage_accounts']
    catalog = manager.get('/api/accounts').json
    assert not catalog['is_owner'] and catalog['accounts'] == []
    assert catalog['available_permissions'] == {'knowledge_base': ['view', 'edit']}
    assert manager.get('/api/account-audit').status_code == 403
    child = manager.post('/api/accounts', json={'username': 'direct'}, headers=ORIGIN).json
    other.post('/api/accounts', json={'username': 'elsewhere'}, headers=ORIGIN)
    path = '/api/accounts/' + str(child['user_id'])
    assert manager.get(path).json['account']['permissions'] == []
    assert not accounts.get(path).json['account']['can_delegate']
    rows = {item['username']: item for item in accounts.get('/api/accounts').json['accounts']}
    assert set(rows) == {'admin', 'lead', 'other-lead', 'direct', 'elsewhere'}
    assert rows['direct']['created_by'] == 'lead' and rows['elsewhere']['created_by'] == 'other-lead'
    assert [item['username'] for item in manager.get('/api/accounts').json['accounts']] == ['direct']
    assert [item['username'] for item in other.get('/api/accounts').json['accounts']] == ['elsewhere']
    for name in ('admin', 'lead', 'other-lead', 'elsewhere'):
        target = '/api/accounts/' + str(rows[name]['id'])
        assert manager.get(target).status_code == 403
        assert manager.patch(target, json={'active': False}, headers=ORIGIN).status_code == 403
        assert manager.patch(target, json={'permissions': []}, headers=ORIGIN).status_code == 403
        assert manager.post(target + '/reset-password', headers=ORIGIN).status_code == 403
        assert manager.delete(target, headers=ORIGIN).status_code == 403
    for module, action in [('accounts', 'manage'), ('matrix', 'view'), ('knowledge_base', 'delete')]:
        payload = {'permissions': [{'module': module, 'action': action}]}
        assert manager.patch(path, json=payload, headers=ORIGIN).status_code == 403
    assert manager.post(path + '/reset-password', headers=ORIGIN).status_code == 200
    assert manager.patch(path, json={'active': False}, headers=ORIGIN).status_code == 200
    assert accounts.patch(path, json={'active': True}, headers=ORIGIN).status_code == 200
    assert manager.delete(path, headers=ORIGIN).status_code == 200
    assert manager.get('/api/accounts').json['accounts'] == []
    assert accounts.delete('/api/accounts/' + str(rows['elsewhere']['id']), headers=ORIGIN).status_code == 200
    events = accounts.get('/api/account-audit').json['entries']
    assert any(e['actor'] == 'lead' and e['action'] == 'create' and e['target'] == 'direct' for e in events)


def test_child_access_tracks_manager_and_cannot_be_redelegated(accounts):
    manager, grant = member_client(accounts, 'manager', 'accounts.manage matrix.view matrix.edit')
    child, assign = member_client(manager, 'direct', 'matrix.view matrix.edit')
    assert child.get('/api/accounts').status_code == 403
    assert child.post('/api/accounts', json={'username': 'third'}, headers=ORIGIN).status_code == 403
    assert not child.get('/api/status').json['can_manage_accounts']
    rows = {item['username']: item for item in accounts.get('/api/accounts').json['accounts']}
    path = '/api/accounts/' + str(rows['manager']['id'])
    child_path = '/api/accounts/' + str(rows['direct']['id'])
    grant('accounts.manage matrix.view')
    assert child.get('/api/status').json['permissions'] == [{'module': 'matrix', 'action': 'view'}]
    assert accounts.get(child_path).json['account']['available_permissions'] == {'matrix': ['view']}
    grant('matrix.view')
    assert manager.get('/api/accounts').status_code == 403
    assert child.get('/api/status').status_code == 401
    assert next(r for r in accounts.get('/api/accounts').json['accounts'] if r['username'] == 'direct')['suspended']
    grant('accounts.manage matrix.view')
    password = accounts.post(child_path + '/reset-password', headers=ORIGIN).json['temporary_password']
    creds = {'username': 'direct', 'password': password}
    assert child.post('/login', json=creds, headers=ORIGIN).status_code == 200
    assert accounts.patch(path, json={'active': False}, headers=ORIGIN).status_code == 200
    assert accounts.patch(path, json={'active': True}, headers=ORIGIN).status_code == 200
    assert child.get('/api/status').status_code == 401
    assert accounts.delete(path, headers=ORIGIN).status_code == 200
    assert not accounts.get(child_path).json['account']['active']
    assert child.post('/login', json=creds, headers=ORIGIN).status_code == 401


def test_data_settings_sync_and_import_are_independent(accounts, monkeypatch):
    user, grant = member_client(accounts, 'data-user', 'data_settings.view')
    steps = []
    monkeypatch.setattr(server, '_run_matrix_sync', lambda mode: steps.append(mode) or {'success': True})
    monkeypatch.setattr(server, '_run_sync_kb_links', lambda: steps.append('links') or {'success': True})
    monkeypatch.setattr(server, '_run_scoring_sync', lambda: steps.append('scoring') or {'success': True})
    sync, upload = '/api/kb/sync_downstream', '/api/kb/import'
    for grants in ('data_settings.view', 'data_settings.sync data_settings.import', 'data_settings.view data_settings.sync'):
        grant(grants)
        assert user.post(upload, data={'mode': 'append'}, headers=ORIGIN).status_code == 403
        assert user.post('/api/kb/check_duplicates', headers=ORIGIN).status_code == 403
        if grants != 'data_settings.view data_settings.sync':
            assert user.post(sync, headers=ORIGIN).status_code == 403
    assert steps == []
    assert user.post(sync, headers=ORIGIN).status_code == 200
    assert steps == ['merge', 'links', 'scoring']
    grant('data_settings.view data_settings.import')
    assert user.post(sync, headers=ORIGIN).status_code == 403
    for form in ({}, {'mode': 'overwrite'}, {'mode': 'upsert'}, {'mode': 'append', 'delete_missing': 'true'}):
        assert user.post(upload, data=form, headers=ORIGIN).status_code == 403
        assert accounts.post(upload, data=form, headers=ORIGIN).status_code == 409
    for path in ('/api/kb/import/mail/latest', '/api/kb/import/preview', '/api/kb/duplicate-check/index/rebuild'):
        assert user.post(path, headers=ORIGIN).status_code == 403
