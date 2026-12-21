from io import BytesIO
from unittest.mock import patch

from openpyxl import load_workbook

import server
from DevTools.test_kb_revision_atomicity import RevisionClient


def test_product_catalog_model_list_exports_one_row_per_model(monkeypatch):
    monkeypatch.setattr(server, 'parse_product_catalog', lambda: {
        '吸尘器': ['H5', '001', '=H7'],
        '扫地机': ['G30'],
        '空分类': [],
    })
    route = '/api/kb/product_catalog/export_models'
    client = server.app.test_client()
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', False)
    assert client.get(route).status_code == 401

    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', True)
    response = client.get(route)
    assert response.status_code == 200
    assert response.mimetype == 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
    assert response.headers['Content-Disposition'].startswith('attachment;')
    assert response.headers['Content-Disposition'].endswith('_product_catalog_models_v1.xlsx')

    workbook = load_workbook(BytesIO(response.data))
    assert list(workbook.active.values) == [
        ('型号', '分类'),
        ('H5', '吸尘器'),
        ('001', '吸尘器'),
        ('=H7', '吸尘器'),
        ('G30', '扫地机'),
    ]
    assert workbook.active['A4'].data_type == 's'


def test_product_catalog_impact_returns_payload_for_added_model():
    current_catalog = {"洗地机": ["A30"]}
    new_catalog = {"洗地机": ["A30", "A30 Pro Ultra 3.0"]}

    with server.app.app_context(), \
            patch.object(server, "parse_product_catalog", return_value=current_catalog), \
            patch.object(server.db.session, "query") as query:
        query.return_value.distinct.return_value.all.return_value = []
        impact = server._build_product_catalog_impact(new_catalog)

    assert impact == {
        "affected_kb_count": 0,
        "removed_models": [],
        "removed_model_count": 0,
        "matrix_column_count": 0,
        "matrix_row_count": 0,
        "orphan_models": [],
        "orphan_model_count": 0,
        "orphan_row_count": 0,
        "requires_confirmation": False,
    }


def test_catalog_release_rows_reads_persisted_model_states_once():
    class Repository:
        def __init__(self):
            self.read_count = 0

        def model_state_map(self):
            self.read_count += 1
            return {"A30": {"release_status": "pending_release", "current_application_id": "APP-1"}}

        def model(self, _model_id):
            raise AssertionError("release rows must use the batched state read")

    repository = Repository()
    with patch.object(server, "parse_product_catalog", return_value={"洗地机": ["A30", "A30 Pro"]}), \
            patch.object(server, "parse_product_release_intents", return_value={}), \
            patch.object(server._NEW_PRODUCT_RELEASE_SERVICE, "repository", repository):
        rows = server._catalog_release_rows()

    assert repository.read_count == 1
    assert [(row["model_id"], row["release_status"]) for row in rows] == [
        ("A30", "pending_release"),
        ("A30 Pro", "released"),
    ]


def test_removed_catalog_model_updates_every_matching_kb_and_writes_audit():
    with server.app.app_context():
        server.db.create_all()
    client = RevisionClient()
    client.tables.setdefault('product_matrix', [])
    client.tables['knowledge_base_v1'][0]['product_name'] = 'A30, G30'
    client.tables['knowledge_base_v1'][1]['product_name'] = 'G30'

    with server.app.test_request_context('/api/kb/product_catalog'):
        affected = server._sync_removed_catalog_models_to_kb(client, ['A30'], 'catalog-op')

    first = next(row for row in client.tables['knowledge_base_v1'] if row['question_wiki_id'] == 'KB-001')
    second = next(row for row in client.tables['knowledge_base_v1'] if row['question_wiki_id'] == 'KB-002')
    assert first['product_name'] == 'G30'
    assert second['product_name'] == 'G30'
    assert len(affected) == 1
    assert len(client.tables['knowledge_base_modifications']) == 1
    change = server._parse_change_meta(client.tables['knowledge_base_modifications'][0]['change_meta'])
    assert 'products' in change['changed_fields']
    assert change['before']['products'] == 'A30, G30'
    assert change['after']['products'] == 'G30'


def test_product_catalog_delete_route_updates_kb_and_returns_affected_count(monkeypatch):
    with server.app.app_context():
        server.db.create_all()
    client = RevisionClient()
    client.tables.setdefault('product_matrix', [])
    client.tables['knowledge_base_v1'][0]['product_name'] = 'A30, G30'
    old_catalog = {'洗地机': ['A30', 'G30']}
    saved_catalog = {'洗地机': ['G30']}
    monkeypatch.setattr(server, 'get_supabase_client', lambda: client)
    monkeypatch.setattr(server, 'parse_product_catalog', lambda: old_catalog)
    monkeypatch.setattr(server, 'parse_product_release_intents', lambda: {})
    monkeypatch.setattr(server, '_catalog_release_rows', lambda: [])
    monkeypatch.setattr(server, '_build_product_catalog_impact', lambda _: {
        'removed_models': ['A30'], 'requires_confirmation': True,
    })
    monkeypatch.setattr(server, 'save_product_catalog', lambda catalog: None)
    monkeypatch.setattr(server, 'save_product_release_intents', lambda intents: None)
    monkeypatch.setattr(server, '_sync_product_catalog_to_matrix', lambda catalog: None)
    monkeypatch.setattr(server.db.session, 'flush', lambda: None)
    monkeypatch.setattr(server.db.session, 'commit', lambda: None)
    monkeypatch.setattr(server.db.session, 'rollback', lambda: None)
    monkeypatch.setattr(server, 'get_model_mappings', lambda: {})
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', True)

    response = server.app.test_client().post('/api/kb/product_catalog', json={
        'catalog': saved_catalog,
        'confirm_cleanup': True,
    })

    assert response.status_code == 200, response.get_json()
    assert response.get_json()['updated_kb_count'] == 1
    row = next(item for item in client.tables['knowledge_base_v1'] if item['question_wiki_id'] == 'KB-001')
    assert row['product_name'] == 'G30'
    assert len(client.tables['knowledge_base_modifications']) == 1


def test_catalog_removal_preserves_other_kb_when_one_audit_fails():
    client = RevisionClient()
    client.tables['product_matrix'] = []
    for row in client.tables['knowledge_base_v1']:
        row['product_name'] = 'A30,G30'
    original_insert = client.insert

    def fail_second_audit(table, data, **kwargs):
        rows = data if isinstance(data, list) else [data]
        if table == 'knowledge_base_modifications' and rows[0].get('question_wiki_id') == 'KB-002':
            raise RuntimeError('second KB audit failed')
        return original_insert(table, data, **kwargs)

    client.insert = fail_second_audit
    results = []
    with server.app.test_request_context('/api/kb/product_catalog'):
        affected = server._sync_removed_catalog_models_to_kb(client, ['A30'], 'catalog-partial', results)
    assert [item['question_wiki_id'] for item in affected] == ['KB-001']
    assert [row['product_name'] for row in client.tables['knowledge_base_v1']] == ['G30', 'A30,G30']
    assert [item['success'] for item in results] == [True, False]
    assert len(client.tables['knowledge_base_modifications']) == 1


def test_catalog_retry_after_local_save_failure_does_not_duplicate_kb_audit(monkeypatch):
    with server.app.app_context():
        server.db.create_all()
    client = RevisionClient()
    client.tables.setdefault('product_matrix', [])
    client.tables['knowledge_base_v1'][0]['product_name'] = 'A30, G30'
    old_catalog = {'洗地机': ['A30', 'G30']}
    saved_catalog = {'洗地机': ['G30']}
    save_attempts = []

    def fail_first_catalog_save(catalog):
        save_attempts.append(catalog)
        if len(save_attempts) == 1:
            raise OSError('simulated catalog file failure')

    monkeypatch.setattr(server, 'get_supabase_client', lambda: client)
    monkeypatch.setattr(server, 'parse_product_catalog', lambda: old_catalog)
    monkeypatch.setattr(server, 'parse_product_release_intents', lambda: {})
    monkeypatch.setattr(server, '_catalog_release_rows', lambda: [])
    monkeypatch.setattr(server, '_build_product_catalog_impact', lambda _: {
        'removed_models': ['A30'], 'requires_confirmation': True,
    })
    monkeypatch.setattr(server, 'save_product_catalog', fail_first_catalog_save)
    monkeypatch.setattr(server, 'save_product_release_intents', lambda intents: None)
    monkeypatch.setattr(server, '_sync_product_catalog_to_matrix', lambda catalog: None)
    monkeypatch.setattr(server.db.session, 'flush', lambda: None)
    monkeypatch.setattr(server.db.session, 'commit', lambda: None)
    monkeypatch.setattr(server.db.session, 'rollback', lambda: None)
    monkeypatch.setattr(server, 'get_model_mappings', lambda: {})
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', True)
    test_client = server.app.test_client()

    first = test_client.post('/api/kb/product_catalog', json={
        'catalog': saved_catalog, 'confirm_cleanup': True,
    })
    assert first.status_code == 500
    assert first.get_json()['retryable'] is True
    assert len(client.tables['knowledge_base_modifications']) == 1

    second = test_client.post('/api/kb/product_catalog', json={
        'catalog': saved_catalog, 'confirm_cleanup': True,
    })
    assert second.status_code == 200, second.get_json()
    assert second.get_json()['updated_kb_count'] == 0
    assert len(client.tables['knowledge_base_modifications']) == 1
