"""Offline matrix API and database concurrency acceptance."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

import server


@pytest.fixture
def matrix(monkeypatch):
    monkeypatch.setitem(server.app.config, 'TESTING', True)
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', True)
    monkeypatch.setitem(server.app.config, 'MULTI_ACCOUNT_ENABLED', False)
    monkeypatch.setattr(server, '_maybe_pull_matrix_and_logs_from_supabase', lambda **kw: None)
    monkeypatch.setattr(server, 'get_supabase_client', lambda: None)
    monkeypatch.setattr(server, 'parse_product_catalog', lambda: {})
    monkeypatch.setattr(server, 'get_model_mappings', lambda: {})
    monkeypatch.setattr(server, '_formal_release_filter_enabled', lambda: False)
    monkeypatch.setattr(server, '_fetch_kb_products_map', lambda *a, **kw: ({}, True))
    with server.app.app_context():
        server.db.create_all()
        from matrix_versioning import upgrade
        upgrade(server.db.engine)
        server.ProductMatrix.query.delete()
        server.MatrixColumn.query.delete()
        server.db.session.add(server.MatrixColumn(product_name='P1', sort_order=1))
        for key in ('K1', 'K2'):
            server.db.session.add(server.ProductMatrix(question_wiki_id=key, product_name='P1',
                question_content='question', answer_content='answer', is_configured=False))
        server.db.session.commit()
    yield server.app.test_client(), server.app.test_client()
    with server.app.app_context():
        server.db.session.remove()


def versions(client):
    response = client.get('/api/matrix/data')
    assert response.status_code == 200, response.json
    return {row['question_wiki_id']: row['products']['P1']['matrix_version'] for row in response.json['data']}


def test_two_clients_cannot_overwrite_the_same_cell(matrix):
    alice, bob = matrix
    base = versions(alice)['K1']
    assert versions(bob)['K1'] == base
    first = alice.post('/api/matrix/update', json=dict(question_wiki_id='K1', product_name='P1',
        is_configured=True, expected_version=base))
    assert first.status_code == 200, first.json
    assert first.json['matrix_version'] > base
    second = bob.post('/api/matrix/update', json=dict(question_wiki_id='K1', product_name='P1',
        is_configured=False, expected_version=base))
    assert second.status_code == 409, second.json
    assert second.json['code'] == 'matrix_version_conflict'
    data = alice.get('/api/matrix/data').json['data']
    assert next(row for row in data if row['question_wiki_id'] == 'K1')['products']['P1']['is_configured'] is True


def test_one_stale_row_prevents_the_whole_batch(matrix):
    alice, bob = matrix
    base = versions(bob)
    assert alice.post('/api/matrix/update', json=dict(question_wiki_id='K1', product_name='P1',
        is_configured=True, expected_version=base['K1'])).status_code == 200
    result = bob.post('/api/matrix/batch_update', json=dict(question_wiki_ids=['K1', 'K2'],
        product_name='P1', is_configured=True, expected_versions=base))
    assert result.status_code == 409, result.json
    assert [item['question_wiki_id'] for item in result.json['conflicts']] == ['K1']
    assert versions(alice)['K2'] == base['K2']


def test_atomic_compare_rejects_concurrent_sessions_and_rolls_back_batch(matrix):
    with server.app.app_context():
        engine = server.db.engine
    before = versions(matrix[0])
    barrier = Barrier(2)
    def write(value):
        with Session(engine) as session:
            rows = session.query(server.ProductMatrix).order_by(server.ProductMatrix.question_wiki_id).all()
            barrier.wait(timeout=10)
            for row in rows:
                row.answer_content = value
            try:
                session.commit()
                return 'saved'
            except StaleDataError:
                session.rollback()
                return 'conflict'
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(write, ['alice', 'bob']))
    assert sorted(results) == ['conflict', 'saved']
    with Session(engine) as session:
        rows = session.query(server.ProductMatrix).all()
        assert len({row.answer_content for row in rows}) == 1
        assert all(row.matrix_version == before[row.question_wiki_id] + 1 for row in rows)


def test_direct_sql_update_invalidates_existing_version(matrix):
    client, _ = matrix
    base = versions(client)['K1']
    with sqlite3.connect(server._DB_PATH) as connection:
        connection.execute("UPDATE product_matrix SET answer_content='changed by sync' WHERE question_wiki_id='K1'")
    assert versions(client)['K1'] > base
    result = client.post('/api/matrix/update', json=dict(question_wiki_id='K1', product_name='P1',
        is_configured=True, expected_version=base))
    assert result.status_code == 409


@pytest.mark.parametrize('payload', [[], {'question_wiki_ids': 'K1', 'product_name': 'P1', 'is_configured': True},
    {'question_wiki_ids': ['K1'], 'product_name': 'P1', 'is_configured': 'false'}])
def test_invalid_batch_is_rejected_without_writes(matrix, payload):
    client, _ = matrix
    before = versions(client)
    assert client.post('/api/matrix/batch_update', json=payload).status_code == 400
    assert versions(client) == before


def test_missing_template_does_not_silently_skip_part_of_batch(matrix):
    client, _ = matrix
    before = versions(client)
    response = client.post('/api/matrix/batch_update', json=dict(question_wiki_ids=['K1', 'unknown'],
        product_name='P1', is_configured=True, expected_versions={**before, 'unknown': 0}))
    assert response.status_code == 409
    assert versions(client) == before


def test_delete_then_rebuild_cannot_reuse_a_previously_seen_version(matrix):
    client, _ = matrix
    base = versions(client)['K1']
    with sqlite3.connect(server._DB_PATH) as connection:
        connection.execute("DELETE FROM product_matrix WHERE question_wiki_id='K1'")
        connection.execute("INSERT INTO product_matrix(question_wiki_id,product_name,is_configured) VALUES('K1','P1',0)")
    rebuilt = versions(client)['K1']
    assert rebuilt > base
    response = client.post('/api/matrix/update', json=dict(question_wiki_id='K1', product_name='P1',
        is_configured=True, expected_version=base))
    assert response.status_code == 409


@pytest.mark.parametrize('path,payload,code', [
    ('/api/matrix/update', dict(question_wiki_id='K1', product_name='P1', is_configured=True), 'matrix_version_required'),
    ('/api/matrix/batch_update', dict(question_wiki_ids=['K1'], product_name='P1', is_configured=True), 'matrix_versions_required'),
])
def test_multi_account_handlers_require_versions(matrix, monkeypatch, path, payload, code):
    client, _ = matrix
    before = versions(client)
    # Authentication is bypassed only in this handler contract test. Account
    # middleware write-denial coverage lives in test_multi_account_api.py.
    monkeypatch.setitem(server.app.config, 'MULTI_ACCOUNT_ENABLED', True)
    with server.app.test_request_context(path, method='POST', json=payload):
        response, status = server.app.view_functions[server.request.endpoint].__wrapped__()
        assert status == 400 and response.json['code'] == code
    monkeypatch.setitem(server.app.config, 'MULTI_ACCOUNT_ENABLED', False)
    assert versions(client) == before


def test_repeated_old_version_request_returns_conflict_without_duplicate_write(matrix):
    client, _ = matrix
    base = versions(client)['K1']
    payload = dict(question_wiki_id='K1', product_name='P1', is_configured=True, expected_version=base)
    first = client.post('/api/matrix/update', json=payload)
    assert first.status_code == 200
    assert client.post('/api/matrix/update', json=payload).status_code == 409
    assert versions(client)['K1'] == first.json['matrix_version']
