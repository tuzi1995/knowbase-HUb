"""End-to-end acceptance against a fresh loopback cluster with synthetic data."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import shutil
import socket
import subprocess
import threading

import psycopg2
import pytest
import server
import new_product_release as release
from test_multi_account_api import accounts, member_client, ORIGIN

ROOT = Path(server.__file__).resolve().parent
SQL = ROOT / '🗄️ 数据库' / 'SQL脚本'


@pytest.fixture(scope='module')
def cluster(tmp_path_factory):
    folder = tmp_path_factory.mktemp('account-acceptance')
    if not all(shutil.which(name) for name in ('initdb', 'pg_ctl', 'pg_dump', 'pg_restore')):
        pytest.skip('PostgreSQL test binaries unavailable')
    directory = str(folder / 'data')
    subprocess.run(['initdb', '-D', directory, '-U', 'synthetic', '-A', 'trust', '--no-locale', '-E', 'UTF8'],
                   capture_output=True, check=True)
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        port = listener.getsockname()[1]
    ctl = ['pg_ctl', '-D', directory, '-w']
    subprocess.run(ctl + ['-l', str(folder / 'pg.log'), '-o', f"-h 127.0.0.1 -p {port} -k ''", 'start'],
                   check=True, capture_output=True, timeout=30)
    try:
        yield dict(host='127.0.0.1', port=port, user='synthetic', database='postgres')
    finally:
        subprocess.run(ctl + ['-m', 'fast', 'stop'], check=True, capture_output=True, timeout=30)


@pytest.fixture
def pg(cluster, accounts, monkeypatch, tmp_path):
    real_connect = psycopg2.connect
    def connect(*args, **kwargs):
        assert not args and all(kwargs.get(k) == v for k, v in cluster.items()), 'outside synthetic cluster'
        return real_connect(**kwargs)
    monkeypatch.setattr(psycopg2, 'connect', connect)
    connection = connect(**cluster)
    connection.autocommit = True
    cur = connection.cursor()
    cur.execute('SELECT current_user, inet_server_port()')
    assert cur.fetchone() == ('synthetic', cluster['port'])
    cur.execute('''DROP SCHEMA public CASCADE; CREATE SCHEMA public;
        CREATE TABLE knowledge_base_v1(question_wiki_id text PRIMARY KEY, question text, answer text,
            product_name text, question_type text, answer_type text, if_bm25 boolean, similar_questions jsonb,
            error_list jsonb, keyword_list jsonb, image_urls jsonb, video_urls jsonb, file_urls jsonb,
            link_type text,link_url text,update_time timestamptz,product_category_name text,
            content_version int DEFAULT 1, review_status text DEFAULT 'unadjusted',content_lifecycle_status text);
        CREATE TABLE knowledge_base_modifications (LIKE knowledge_base_v1, id bigserial PRIMARY KEY,
            kb_id text, modifier text, modification_time timestamptz, change_type text, change_meta jsonb,
            operation_id text, base_version int, committed_version int, submitted_version int, conflict_resolution text);
        CREATE TABLE kb_tags(id text PRIMARY KEY, name text, created_at timestamptz);
        CREATE TABLE kb_item_tags(question_wiki_id text,tag_id text,library_type text);
        CREATE TABLE product_matrix(question_wiki_id text, product_name text, is_configured boolean,
            manual_edit boolean, edit_source text, last_synced_at timestamptz, question_content text,
            answer_content text, update_time text, product_category text, PRIMARY KEY(question_wiki_id, product_name));
        CREATE TABLE matrix_column(product_name text PRIMARY KEY,sort_order int);
        CREATE TABLE matrix_submit_operation(operation_id text PRIMARY KEY, status text, attempts int,
            created_by text, error_message text, updated_at timestamptz);
        CREATE TABLE button(operation_id text, question_wiki_id text, product_name text, old_is_configured boolean,
            new_is_configured boolean,edit_source text,submitted_by text,submitted_at timestamptz,
            PRIMARY KEY(operation_id,question_wiki_id,product_name));''')
    for file in (SQL / '20260921_new_product_release_expand.sql', SQL / '20260911_preserve_kb_products_on_matrix_submit.sql',
                 ROOT / 'Scripts/migrate_multi_account.sql'):
        cur.execute(file.read_text())
    cur.execute('''INSERT INTO knowledge_base_v1(question_wiki_id,question,answer,product_name,kb_scope)
        VALUES ('K1','共享问题','原答案','P1','formal'),('K2','第二条','原答案','P1','formal');
        INSERT INTO product_matrix(question_wiki_id,product_name,is_configured,association_status,release_status)
        VALUES ('K1','P1',true,'active','released'),('K2','P1',true,'active','released');
        INSERT INTO product_release_migration_batch(migration_batch_id,status) VALUES ('qa','passed');
        INSERT INTO product_release_reconciliation(migration_batch_id,reconciliation_status) VALUES ('qa','passed');
        UPDATE release_migration_exit_switch SET enabled=true,migration_batch_id='qa';''')
    def allow_synthetic(operation):
        assert operation.startswith('Local PostgreSQL ')
    monkeypatch.setattr(server, '_assert_external_write_allowed', allow_synthetic)
    monkeypatch.setattr(server, 'get_supabase_client', lambda: server.LocalPostgreSQLClient(cluster))
    monkeypatch.setattr(server, '_get_config_path', lambda name: str(tmp_path / name))
    monkeypatch.setattr(server, 'parse_product_catalog', lambda: {'分类': ['P1', 'P2', 'P3']})
    monkeypatch.setattr(server, 'get_model_mappings', lambda: {})
    monkeypatch.setattr(server, '_catalog_release_rows', lambda: [dict(model_id=m, release_status='released') for m in ('P1','P2','P3')])
    monkeypatch.setattr(server, 'invalidate_relationships_for_source_change', lambda *a, **kw: {})
    monkeypatch.setattr(server.requests.sessions.Session, 'request', lambda *a, **kw: pytest.fail('external network'))
    repo = release.PostgresReleaseRepository(connect=lambda: connect(**cluster))
    svc = release.ProductReleaseService(repository=repo, token_secret='synthetic-only')
    svc.set_enabled(True)
    monkeypatch.setattr(server, '_NEW_PRODUCT_RELEASE_SERVICE', svc)
    try:
        yield cur, accounts, svc
    finally:
        connection.close()


def test_two_real_kb_writers_batch_and_audit_failure(pg):
    cur, owner, _ = pg
    member, _ = member_client(owner, 'writer', 'knowledge_base.view knowledge_base.edit')
    for client in [owner, member]:
        assert client.get('/api/kb/item?id=K1').json['data']['content_version'] == 1
    barrier = threading.Barrier(2)
    def write(pair):
        client, actor = pair
        data = dict(question_wiki_id='K1', answer=actor, base_version=1, operation_id='edit-'+actor, modifier='forged')
        barrier.wait(timeout=10)
        return client.post('/api/kb/update', json=data, headers=ORIGIN), client, data
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(write, [(owner,'admin'), (member,'writer')]))
    assert sorted(r.status_code for r, _, _ in results) == [200,409], [r.json for r,_,_ in results]
    _, winner, payload = next(row for row in results if row[0].status_code == 200)
    _, loser, _ = next(row for row in results if row[0].status_code == 409)
    assert winner.post('/api/kb/update', json=payload, headers=ORIGIN).json['idempotent']
    assert loser.post('/api/kb/update', json=payload, headers=ORIGIN).status_code == 409
    assert winner.post('/api/kb/update', json=dict(payload, answer='changed'), headers=ORIGIN).status_code == 409
    cur.execute('SELECT modifier, committed_version FROM knowledge_base_modifications')
    assert cur.fetchall() == [(payload['answer'], 2)]
    batch = dict(ids=['K1','K2'], expected_versions={'K1':1,'K2':1}, operation_id='batch',
                 operations=[dict(field='if_bm25',value=True)])
    result = member.post('/api/kb/batch-update', json=batch, headers=ORIGIN)
    assert result.status_code == 409 and result.json['changed_ids'] == ['K1'], result.json
    cur.execute("ALTER TABLE knowledge_base_modifications ADD CONSTRAINT inject_failure CHECK(operation_id <> 'batch')")
    batch['expected_versions']['K1'] = 2
    assert member.post('/api/kb/batch-update', json=batch, headers=ORIGIN).status_code == 500
    cur.execute('SELECT content_version,if_bm25 FROM knowledge_base_v1 ORDER BY question_wiki_id')
    assert cur.fetchall() == [(2,None),(1,None)]
    cur.execute('ALTER TABLE knowledge_base_modifications DROP CONSTRAINT inject_failure')
    result = member.post('/api/kb/batch-update', json=batch, headers=ORIGIN)
    assert result.status_code == 200, result.json
    assert member.post('/api/kb/batch-update', json=batch, headers=ORIGIN).json['idempotent']
    assert owner.post('/api/kb/batch-update', json=batch, headers=ORIGIN).status_code == 409
    delete = dict(ids=['K1'],expected_versions={'K1':3},operation_id='delete')
    result = owner.post('/api/kb/delete', json=delete, headers=ORIGIN)
    assert result.status_code == 200, result.json
    assert owner.post('/api/kb/delete', json=delete, headers=ORIGIN).json['idempotent']
    cur.execute("SELECT content_version,review_status FROM knowledge_base_v1 WHERE question_wiki_id='K1'")
    assert cur.fetchone() == (4,'deleting')


def test_matrix_real_rpc_partial_failure_and_retry(pg):
    cur, owner, _ = pg
    import matrix_versioning
    with server.app.app_context():
        matrix_versioning.upgrade(server.db.engine)
        server.ProductMatrix.query.delete()
        server.MatrixColumn.query.delete()
        server.MatrixCloneReviewBatch.query.delete()
        server.MatrixSubmitOperation.query.delete()
        server.Button.query.delete()
        server.db.session.add(server.MatrixColumn(product_name='P2', sort_order=1))
        for wid in ['K1','K2']:
            server.db.session.add(server.ProductMatrix(question_wiki_id=wid, product_name='P2', is_configured=False))
        server.db.session.commit()
    member, grant = member_client(owner, 'editor', 'matrix.view matrix.edit')
    def post(path, payload):
        return member.post('/api/matrix/'+path, json=payload, headers=ORIGIN)
    rows = member.get('/api/matrix/data').json['data']
    versions = {row['question_wiki_id']:row['products']['P2']['matrix_version'] for row in rows}
    response = post('batch_update',dict(question_wiki_ids=['K1','K2'],product_name='P2',is_configured=True,expected_versions=versions))
    assert response.status_code == 200, response.json
    assert post('submit_changes', {}).status_code == 403
    grant('matrix.view matrix.review')
    response = post('mismatch_changes', {})
    assert response.status_code == 200, response.json
    changes = response.json['changes']
    assert len(changes) == 2
    submission = dict(operation_id='matrix-check', changes=changes)
    changes[0]['expected_version'] -= 1
    assert post('submit_changes', submission).status_code == 409
    changes[0]['expected_version'] += 1
    cur.execute("ALTER TABLE knowledge_base_modifications ADD CONSTRAINT inject_failure CHECK(question_wiki_id <> 'K2')")
    result = post('submit_changes', submission)
    assert result.status_code == 200 and result.json['partial_success'], result.json
    cur.execute('SELECT question_wiki_id,modifier FROM knowledge_base_modifications')
    assert cur.fetchall() == [('K1','editor')]
    cur.execute('ALTER TABLE knowledge_base_modifications DROP CONSTRAINT inject_failure')
    result = post('submit_changes', submission)
    assert result.status_code == 200 and not result.json['partial_success'], result.json
    assert post('submit_changes', submission).json['idempotent']
    assert owner.post('/api/matrix/submit_changes', json=submission, headers=ORIGIN).status_code == 409
    cur.execute('SELECT product_name,content_version FROM knowledge_base_v1')
    assert cur.fetchall() == [('P1, P2',2)] * 2
    cur.execute('SELECT count(*) FROM knowledge_base_modifications')
    assert cur.fetchone() == (2,)


def test_real_release_stale_preview_audit_failure_and_retry(pg):
    cur, admin, service = pg
    repo = service.repository
    repo.ensure_model('P2', actor='admin')
    editor, grant = member_client(admin, 'publisher', 'new_product_entry.view new_product_entry.edit knowledge_base.view knowledge_base.edit')
    path = '/api/new-product-release/models/P2/'
    token = editor.get(path+'preview').json['preview']['preview_token']
    data = dict(is_create=False, baseline_content_version=1, model_ids=['P2'], trigger_model_ids=['P2'],
                effect_mode='with_model_release', operation_id='wait', changed_fields=['answer'],
                actor='forged', confirmed_by='forged', snapshot=dict(question='共享问题',answer='待发布',product_name='P1, P2'))
    save = editor.post('/api/kb/K1/changes', json=data, headers=ORIGIN)
    assert save.status_code == 200, save.json
    assert save.json['pending']['created_by'] == 'publisher'
    assert editor.post('/api/kb/K1/changes', json=data, headers=ORIGIN).json['idempotent']
    publish = dict(preview_token=token,idempotency_key='publish-1',requested_by='forged',public_kb_confirmed=True)
    assert editor.post(path+'publish', json=publish, headers=ORIGIN).status_code == 403
    grant('new_product_entry.view new_product_entry.publish')
    assert editor.post(path+'publish', json=publish, headers=ORIGIN).status_code == 409
    publish['preview_token'] = editor.get(path+'preview').json['preview']['preview_token']
    cur.execute('ALTER TABLE knowledge_base_modifications ADD CONSTRAINT injected CHECK(false)')
    result = editor.post(path+'publish', json=publish, headers=ORIGIN)
    assert result.status_code == 503, result.json
    cur.execute("SELECT answer FROM knowledge_base_v1 WHERE question_wiki_id='K1'")
    assert cur.fetchone() == ('原答案',)
    assert repo.model('P2')['release_status'] == 'pending_release'
    cur.execute('ALTER TABLE knowledge_base_modifications DROP CONSTRAINT injected')
    result = editor.post(path+'publish', json=publish, headers=ORIGIN)
    assert result.status_code == 200, result.json
    assert editor.post(path+'publish', json=publish, headers=ORIGIN).json['idempotent']
    assert admin.post(path+'publish', json=publish, headers=ORIGIN).status_code == 409
    cur.execute('SELECT modifier FROM knowledge_base_modifications')
    assert cur.fetchall() == [('publisher',)]
    cur.execute("SELECT answer,content_version FROM knowledge_base_v1 WHERE question_wiki_id='K1'")
    assert cur.fetchone() == ('待发布',2)
    cur.execute('SELECT count(*) FROM product_release_business_outbox')
    assert cur.fetchone() == (1,)


def test_two_browser_sessions_conflict_and_revocation(pg):
    from werkzeug.serving import make_server
    sync_playwright = pytest.importorskip('playwright.sync_api').sync_playwright
    cur, owner, _ = pg
    created = owner.post('/api/accounts', json={'username':'browser'}, headers=ORIGIN).json
    http = make_server('127.0.0.1', 0, server.app, threaded=True)
    origin = 'http://127.0.0.1:' + str(http.server_port)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as playwright:
            shells = sorted((Path.home() / 'Library/Caches/ms-playwright').glob('chromium_headless_shell-*/*/chrome-headless-shell'))
            browser = playwright.chromium.launch(executable_path=str(shells[-1]) if shells else None)
            pages = []
            for name, password in [('admin','admin-password'), ('browser',created['temporary_password'])]:
                context = browser.new_context()
                context.route('**/*', lambda route: route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
                page = context.new_page()
                page.set_default_timeout(6000)
                page.on('pageerror', lambda error: print('JS error', error))
                page.on('response',lambda r: print(r.status,r.url) if r.status>=400 else None)
                page.goto(origin)
                page.locator('#username').fill(name)
                page.locator('#password').fill(password)
                page.locator('#loginBtn').click()
                page.locator('#currentUser').filter(has_text=name).wait_for(state='attached')
                pages.append(page)
            admin, member = pages
            admin.get_by_role('button', name='账号管理').click()
            member.get_by_text('暂无已授权功能，请联系主账号').wait_for()
            admin.get_by_role('button', name='配置权限').first.click()
            kb = admin.get_by_role('group', name='知识库', exact=True)
            kb.get_by_text('查看', exact=True).click()
            admin.get_by_role('button', name='保存权限').click()
            admin.get_by_role('button', name='配置权限').first.wait_for()
            member.reload()
            member.get_by_text('共享问题', exact=True).first.wait_for()
            assert member.locator('[data-kb-action="edit-id"]:visible').count() == 0
            admin.get_by_role('button', name='配置权限').first.click()
            kb.get_by_text('编辑', exact=True).click()
            admin.get_by_role('button', name='保存权限').click()
            admin.get_by_role('button', name='关闭账号管理', exact=True).click()
            member.reload()
            for page, value in [(admin,'甲保存'),(member,'乙草稿')]:
                page.locator('[data-kb-action="edit-id"][data-kb-value="K1"]').first.click()
                page.locator('#kbEditForm:not([inert]) #questionEditor').fill(value)
            dismiss_dialog = lambda dialog: dialog.dismiss()
            for page, status in [(admin,200),(member,409)]:
                page.on('dialog', dismiss_dialog)
                with page.expect_response('**/api/kb/update') as saved:
                    page.locator('#saveKBItemBtn').click()
                assert saved.value.status == status, saved.value.text()
            assert member.locator('#questionEditor').input_value() == '乙草稿'
            evidence = Path('outputs/multi-account-release')
            evidence.mkdir(parents=True, exist_ok=True)
            member.screenshot(path=str(evidence / 'knowledge-conflict.png'))
            cur.execute("SELECT question FROM knowledge_base_v1 WHERE question_wiki_id='K1'")
            assert cur.fetchone() == ('甲保存',)
            assert owner.patch('/api/accounts/'+str(created['user_id']),json={'active':False},headers=ORIGIN).status_code == 200
            assert member.request.get(origin+'/api/status').status == 401
            admin.remove_listener('dialog', dismiss_dialog)
            admin.on('dialog', lambda dialog: dialog.accept())
            admin.reload()
            admin.get_by_role('button', name='账号管理', exact=True).click()
            with admin.expect_response(lambda response: response.request.method == 'DELETE' and '/api/accounts/' in response.url) as removed:
                admin.get_by_role('button', name='删除子账号', exact=True).click()
            assert removed.value.status == 200
            admin.get_by_role('button', name='删除子账号', exact=True).wait_for(state='detached')
            assert member.request.post(origin+'/login', data=json.dumps({'username': 'browser', 'password': created['temporary_password']}), headers={'Origin': origin, 'Content-Type': 'application/json'}).status == 401
            assert any(entry['action'] == 'delete' and entry['target'] == 'browser' for entry in owner.get('/api/account-audit').json['entries'])
            browser.close()
    finally:
        http.shutdown()
        http.server_close()
        thread.join(5)


def test_clone_review_to_pending_release_and_publish(pg, monkeypatch):
    cur, owner, service = pg
    import matrix_versioning
    with server.app.app_context():
        matrix_versioning.upgrade(server.db.engine)
        for model in (server.MatrixCloneReviewItem, server.MatrixCloneDifferenceRule,
                      server.MatrixCloneReviewBatch, server.ProductMatrix, server.MatrixColumn,
                      server.MatrixSubmitOperation, server.Button):
            model.query.delete()
        for product in ['P1', 'P2']:
            server.db.session.add(server.MatrixColumn(product_name=product, sort_order=1))
        server.db.session.add(server.ProductMatrix(question_wiki_id='K1', product_name='P1',
            is_configured=True, question_content='共享问题', answer_content='原答案', product_category='分类'))
        server.db.session.commit()
    service.repository.ensure_model('P2', actor='admin')
    monkeypatch.setattr(server, '_catalog_release_rows', lambda: [dict(model_id='P1',release_status='released'), dict(model_id='P2',release_status='pending_release')])
    # Only the external AI provider is deterministic. HTTP, SQLite, PostgreSQL,
    # review decisions, formal submission and publication execute real code.
    monkeypatch.setattr(server, '_clone_review_ai_rules', lambda *a, **kw: ([], 'success', []) if kw.get('include_warnings') else ([], 'success'))
    editor, grant = member_client(owner, 'cloner', 'new_product_entry.view new_product_entry.edit new_product_entry.review new_product_entry.publish matrix.view matrix.review')
    response = editor.post('/api/matrix/clone_config', json=dict(mode='model', source='P1', targets=['P2'],
        strategy='append', scope={'mode':'all'}, operation_id='clone-full',
        review=dict(enabled=True, auto_scan=True, async_processing=False,
                    detection_methods=['manual_difference_ai'], manual_difference_text='两型号此项功能一致')),
        headers=ORIGIN)
    assert response.status_code == 200, response.json
    batch_id = response.json['review_batch_id']
    path = '/api/matrix/clone-review/'+batch_id
    detail = editor.get(path).json
    assert detail['items'] and detail['created_by'] == 'cloner', detail
    assert owner.get(path).status_code == 404
    complete = editor.post(path+'/complete', json={'manual_scope_confirmed':True,'rules_confirmed':True},
                           headers=dict(ORIGIN, **{'If-Match':detail['revision']}))
    assert complete.status_code == 200, complete.json
    changes = complete.json['expected_submit_changes']
    submission=dict(operation_id='clone-submit',source_code='new_product_entry',changes=changes)
    # A remote source update after review invalidates the reviewed knowledge.
    cur.execute("UPDATE knowledge_base_v1 SET answer='changed externally' WHERE question_wiki_id='K1'")
    stale=editor.post('/api/matrix/submit_changes',json=submission,headers=ORIGIN)
    assert stale.status_code == 409 and stale.json['code']=='knowledge_revision_stale',stale.json
    cur.execute("UPDATE knowledge_base_v1 SET answer='原答案' WHERE question_wiki_id='K1'")
    submitted=editor.post('/api/matrix/submit_changes',json=submission,headers=ORIGIN)
    assert submitted.status_code == 200 and submitted.json['success'],submitted.json
    cur.execute("SELECT product_name,content_version FROM knowledge_base_v1 WHERE question_wiki_id='K1'")
    assert cur.fetchone() == ('P1',1)
    preview=editor.get('/api/new-product-release/models/P2/preview').json['preview']
    published=editor.post('/api/new-product-release/models/P2/publish',json=dict(preview_token=preview['preview_token'],
        idempotency_key='clone-publish',public_kb_confirmed=True),headers=ORIGIN)
    assert published.status_code == 200,published.json
    cur.execute("SELECT product_name,content_version,answer FROM knowledge_base_v1 WHERE question_wiki_id='K1'")
    assert cur.fetchone() == ('P1, P2',2,'原答案')


def test_readiness_checks_real_postgres_schema(pg, cluster):
    import multi_account_readiness
    cur, _, _ = pg
    # The fixture's connector asserts the synthetic target identity. Connect
    # timeout is harmless but the strict boundary accepts only target fields.
    # Reuse the strict connection factory while allowing its timeout option.
    import psycopg2
    strict = psycopg2.connect
    def connect(**kwargs):
        kwargs.pop('connect_timeout', None)
        return strict(**kwargs)
    from unittest.mock import patch
    with patch.object(psycopg2, 'connect', connect):
        multi_account_readiness.validate_postgres(cluster)
        cur.execute('DROP TABLE kb_operation_receipt')
        with pytest.raises(RuntimeError,match='receipt migration'):
            multi_account_readiness.validate_postgres(cluster)


def test_two_real_publishers_and_changed_baseline(pg):
    cur, owner, service = pg
    service.repository.ensure_model('P2', actor='admin')
    editor, _ = member_client(owner,'release-editor','new_product_entry.view new_product_entry.edit knowledge_base.view knowledge_base.edit')
    data=dict(is_create=False,baseline_content_version=1,model_ids=['P2'],trigger_model_ids=['P2'],
              effect_mode='with_model_release',operation_id='two-publish-save',changed_fields=['answer'],
              snapshot=dict(question='共享问题',answer='发布内容',product_name='P1, P2'))
    assert editor.post('/api/kb/K1/changes',json=data,headers=ORIGIN).status_code == 200
    first,_=member_client(owner,'publisher-a','new_product_entry.view new_product_entry.publish')
    second,_=member_client(owner,'publisher-b','new_product_entry.view new_product_entry.publish')
    path='/api/new-product-release/models/P2/'
    token=first.get(path+'preview').json['preview']['preview_token']
    # Preview remains a domain snapshot, so publication also validates the real
    # knowledge row while holding the PostgreSQL transaction lock.
    cur.execute("UPDATE knowledge_base_v1 SET content_version=2,answer='concurrent' WHERE question_wiki_id='K1'")
    response=first.post(path+'publish',json=dict(preview_token=token,idempotency_key='stale-release',public_kb_confirmed=True),headers=ORIGIN)
    assert response.status_code==409,response.json
    cur.execute("UPDATE knowledge_base_v1 SET content_version=1,answer='原答案' WHERE question_wiki_id='K1'")
    barrier=threading.Barrier(2)
    def publish(pair):
        client,key=pair
        barrier.wait(5)
        return client.post(path+'publish',json=dict(preview_token=token,idempotency_key=key,public_kb_confirmed=True),headers=ORIGIN)
    with ThreadPoolExecutor(2) as pool:
        responses=list(pool.map(publish,[(first,'release-a'),(second,'release-b')]))
    assert sorted(r.status_code for r in responses)==[200,409],[r.json for r in responses]
    cur.execute("SELECT count(*) FROM product_release_batch WHERE release_status='completed'")
    assert cur.fetchone()==(1,)
    cur.execute('SELECT count(*) FROM knowledge_base_modifications')
    assert cur.fetchone()==(1,)
    cur.execute('SELECT count(*) FROM product_release_business_outbox')
    assert cur.fetchone()==(1,)


def test_browser_matrix_permissions_and_conflict(pg):
    from werkzeug.serving import make_server
    sync_playwright = pytest.importorskip('playwright.sync_api').sync_playwright
    _, owner, _ = pg
    import matrix_versioning
    with server.app.app_context():
        matrix_versioning.upgrade(server.db.engine)
        server.ProductMatrix.query.delete()
        server.MatrixColumn.query.delete()
        server.db.session.add(server.MatrixColumn(product_name='P2',sort_order=1))
        server.db.session.add(server.ProductMatrix(question_wiki_id='K1',product_name='P2',is_configured=False,
                                                   question_content='共享问题',answer_content='原答案'))
        server.db.session.commit()
    created=owner.post('/api/accounts',json={'username':'matrix-browser'},headers=ORIGIN).json
    def grant(actions):
        response=owner.patch('/api/accounts/'+str(created['user_id']),json={'permissions':[
            dict(module='matrix',action=action) for action in actions]},headers=ORIGIN)
        assert response.status_code==200
    grant(['view'])
    http=make_server('127.0.0.1',0,server.app,threaded=True)
    origin='http://127.0.0.1:'+str(http.server_port)
    thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
    try:
        with sync_playwright() as p:
            shells=sorted((Path.home()/'Library/Caches/ms-playwright').glob('chromium_headless_shell-*/*/chrome-headless-shell'))
            browser=p.chromium.launch(executable_path=str(shells[-1]) if shells else None)
            pages=[]
            for username,password in [('admin','admin-password'),('matrix-browser',created['temporary_password'])]:
                context=browser.new_context(viewport={'width':1600,'height':1000})
                context.route('**/*',lambda route: route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
                page=context.new_page();page.set_default_timeout(6000);page.goto(origin)
                page.locator('#username').fill(username);page.locator('#password').fill(password);page.locator('#loginBtn').click()
                page.locator('#tab-matrixView').click()
                page.locator('td.matrix-config-cell[data-question-wiki-id="K1"][data-product="P2"]').wait_for()
                pages.append(page)
            admin,member=pages
            selector='td.matrix-config-cell[data-question-wiki-id="K1"][data-product="P2"]'
            assert member.locator(selector).evaluate("element => getComputedStyle(element).pointerEvents")=='none'
            assert not member.locator('#tab-kbView').is_visible()
            grant(['view','edit']);member.reload();member.locator(selector).wait_for()
            for page in [admin,member]:
                assert page.locator(selector).evaluate("element => getComputedStyle(element).pointerEvents")!='none'
            with admin.expect_response('**/api/matrix/update') as response:
                admin.locator(selector).click()
            assert response.value.status==200
            with member.expect_response('**/api/matrix/update') as response:
                member.locator(selector).click()
            assert response.value.status==409
            # The stale browser keeps the previous displayed value after failure.
            assert member.locator(selector+' .matrix-cell-unconfigured').count()==1
            evidence = Path('outputs/multi-account-release')
            evidence.mkdir(parents=True, exist_ok=True)
            member.screenshot(path=str(evidence / 'matrix-conflict.png'))
            assert owner.patch('/api/accounts/'+str(created['user_id']),json={'permissions':[
                {'module':'new_product_entry','action':'view'}]},headers=ORIGIN).status_code==200
            member.reload()
            member.locator('#newProductEntryView:not(.d-none)').wait_for()
            assert member.locator('[onclick="openCopyConfigModal()"]:visible').count()==0
            assert member.get_by_role('button',name='新增待上线型号').count()==0
            assert member.locator('#newProductReleasePublishBtn:visible').count()==0
            member.screenshot(path=str(evidence / 'new-product-readonly.png'))
            browser.close()
    finally:
        http.shutdown();http.server_close();thread.join(5)


def test_wsgi_import_with_migrated_databases(pg, cluster, tmp_path):
    import json
    import os
    from unittest.mock import patch
    import multi_account_readiness
    strict=psycopg2.connect
    def connect(**kwargs):
        kwargs.pop('connect_timeout',None)
        return strict(**kwargs)
    with patch.object(psycopg2,'connect',connect):
        multi_account_readiness.validate_postgres(cluster)
    config_dir=tmp_path/'config';config_dir.mkdir()
    (config_dir/'supabase_config_local.json').write_text(json.dumps({'local_db':cluster}))
    env={k:v for k,v in os.environ.items() if not k.startswith(('KMATRIX_','PYTEST_'))}
    env.update(KMATRIX_MULTI_ACCOUNT_ENABLED='1',KMATRIX_TESTING='1',
               KMATRIX_SQLITE_PATH=server._DB_PATH,KMATRIX_CONFIG_DIR=str(config_dir),
               KMATRIX_INSTANCE_DIR=str(tmp_path),KMATRIX_SECRET_KEY='synthetic-isolated-key-at-least-thirty-two-chars')
    script="""
import server
assert server.app.config['MULTI_ACCOUNT_ENABLED']
assert len(list(server.app.url_map.iter_rules())) > 200
print('wsgi-multi-account-ready')
"""
    result=subprocess.run([str(Path(__import__('sys').executable)),'-c',script],cwd=ROOT,
                          env=env,capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr+result.stdout
    assert 'wsgi-multi-account-ready' in result.stdout
    import importlib.util
    import zipfile
    spec = importlib.util.spec_from_file_location('acceptance_package', ROOT.parent / '🚀 启动脚本/package_deploy.py')
    packaging = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(packaging)
    package = packaging.package_project(tmp_path / 'packages')
    extracted = tmp_path / 'extracted'
    with zipfile.ZipFile(package) as archive:
        archive.extractall(extracted)
    result = subprocess.run([str(Path(__import__('sys').executable)), '-c', script], cwd=extracted,
                            env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr + result.stdout
    assert 'wsgi-multi-account-ready' in result.stdout
