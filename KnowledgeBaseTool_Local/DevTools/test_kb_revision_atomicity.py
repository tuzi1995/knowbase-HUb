from copy import deepcopy

import pytest

import server
from DevTools.test_kb_batch_update import FakeResponse, InMemoryKnowledgeClient


class RevisionClient(InMemoryKnowledgeClient):
    def __init__(self):
        super().__init__()
        for row in self.tables['knowledge_base_v1']:
            row.update(kb_scope='formal', content_version=1)
        self.tables.update(kb_scores=[], link_previews=[], release_migration_exit_switch=[])
        self.failure_table = None
        self._defer_commit = False

    def begin_kb_revision_transaction(self):
        self._original = deepcopy(self.tables)
        self._defer_commit = True

    def commit_deferred_transaction(self):
        self._defer_commit = False

    def rollback_deferred_transaction(self):
        self.tables = self._original
        self._defer_commit = False

    def close(self):
        pass

    def select_all(self, table, use_formal=True, **kwargs):
        if table in ('knowledge_base_modifications', 'release_migration_exit_switch'):
            kwargs.setdefault('order_by', None)
        return super().select_all(table, **kwargs)

    def select(self, table, page=1, page_size=1000, **kwargs):
        kwargs.setdefault('order_by', None)
        rows = self.select_all(table, **kwargs)
        return FakeResponse(data=rows[(page - 1) * page_size:page * page_size])

    def insert(self, table, data, **kwargs):
        if self.failure_table == table:
            raise RuntimeError('simulated write failure')
        return super().insert(table, data, **kwargs)

    def update(self, table, data, filters, returning=False):
        if self.failure_table == table:
            return FakeResponse(500, text='simulated write failure')
        rows = [row for row in self.tables[table] if self._matches(row, filters)]
        for row in rows:
            row.update(data)
        return FakeResponse(data=[dict(row) for row in rows] if returning else [])

    def delete(self, table, filters):
        if self.failure_table == table:
            return FakeResponse(500, text='simulated write failure')
        return super().delete(table, filters)


@pytest.fixture
def revision_client(monkeypatch):
    client = RevisionClient()
    monkeypatch.setattr(server, 'get_supabase_client', lambda: client)
    monkeypatch.setattr(server, 'generate_kb_id', lambda _: 'KB-NEW')
    monkeypatch.setattr(server, 'invalidate_relationships_for_source_change', lambda *args: {})
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', True)
    return client, server.app.test_client()


@pytest.mark.parametrize('path,payload', [
    ('update', {'question': '新问题', 'answer': '新答案'}),
    ('update', {'question_wiki_id': 'KB-001', 'answer': '改过的答案'}),
    ('update', {'question_wiki_id': 'KB-001', 'kb_tags': ['事务标签']}),
    ('batch-update', {'ids': ['KB-001', 'KB-002'], 'operations': [
        {'field': 'question_type', 'value': '售后'},
        {'field': 'kb_tags', 'mode': 'add', 'values': ['新标签']},
    ]}),
    ('delete', {'ids': ['KB-001', 'KB-002']}),
])
def test_failed_audit_leaves_knowledge_and_tags_unchanged(revision_client, path, payload):
    client, http = revision_client
    original = deepcopy(client.tables)
    client.failure_table = 'knowledge_base_modifications'

    response = http.post('/api/kb/' + path, json=payload)

    assert (response.status_code, client.tables == original) == (500, True), response.get_json()
    assert response.get_json()['success'] is False


def test_completion_rolls_back_cleanup_when_preview_removal_fails(revision_client):
    client, http = revision_client
    client.tables['knowledge_base_v1'][0]['review_status'] = 'deleting'
    client.tables['knowledge_base_v1'][1]['review_status'] = 'modifying'
    client.tables['knowledge_base_modifications'] = [
        {'id': 1, 'kb_id': 'KB-001', 'change_type': 'delete', 'record_scope': 'formal'},
        {'id': 2, 'kb_id': 'KB-002', 'change_type': 'edit', 'record_scope': 'formal'},
    ]
    client.tables['kb_scores'] = [{'kb_id': 'KB-001'}]
    client.tables['link_previews'] = [{'id': 'preview', 'kb_id': 'KB-001'}]
    original = deepcopy(client.tables)
    client.failure_table = 'link_previews'

    response = http.post('/api/kb/complete_revision')

    assert (response.status_code, client.tables == original) == (500, True), response.get_json()


def test_item_tag_endpoint_rolls_back_mapping_and_version_when_audit_fails(revision_client):
    client, http = revision_client
    original = deepcopy(client.tables)
    client.failure_table = 'knowledge_base_modifications'

    response = http.put('/api/kb/item/tags', json={
        'libraryType': 'current', 'question_wiki_id': 'KB-001', 'tagNames': ['事务标签'],
    })

    assert response.status_code == 500
    assert client.tables == original


def test_item_tag_endpoint_commits_mapping_version_and_audit_together(revision_client):
    client, http = revision_client

    response = http.put('/api/kb/item/tags', json={
        'libraryType': 'current', 'question_wiki_id': 'KB-001', 'tagNames': ['新标签'],
    })

    assert response.status_code == 200, response.get_json()
    row = next(item for item in client.tables['knowledge_base_v1'] if item['question_wiki_id'] == 'KB-001')
    assert row['content_version'] == 2
    assert row['review_status'] == 'modifying'
    log = client.tables['knowledge_base_modifications'][0]
    assert log['change_type'] == 'edit'
    assert log['base_version'] == 1
    assert log['committed_version'] == 2


def test_retrying_delete_repairs_a_missing_delete_audit_row(revision_client):
    client, http = revision_client
    client.tables['knowledge_base_v1'][0]['review_status'] = 'deleting'

    response = http.post('/api/kb/delete', json={'ids': ['KB-001']})

    assert response.status_code == 200, response.get_json()
    assert response.get_json()['newly_marked_count'] == 1
    assert len(client.tables['knowledge_base_modifications']) == 1
    assert client.tables['knowledge_base_modifications'][0]['change_type'] == 'delete'


def test_complete_revision_rolls_back_when_status_reset_fails(revision_client):
    client, http = revision_client
    client.tables['knowledge_base_v1'][0]['review_status'] = 'modifying'
    original = deepcopy(client.tables)
    client.failure_table = 'knowledge_base_v1'

    response = http.post('/api/kb/complete_revision')

    assert response.status_code == 500
    assert client.tables == original


def test_complete_revision_repairs_missing_delete_log_before_physical_delete(revision_client):
    client, http = revision_client
    client.tables['knowledge_base_v1'][0]['review_status'] = 'deleting'

    response = http.post('/api/kb/complete_revision')

    assert response.status_code == 200, response.get_json()
    assert not any(row['question_wiki_id'] == 'KB-001' for row in client.tables['knowledge_base_v1'])
    delete_logs = [row for row in client.tables['knowledge_base_modifications']
                   if row.get('kb_id') == 'KB-001' and row.get('change_type') == 'delete']
    assert len(delete_logs) == 1


def test_editing_deleting_item_changes_status_and_completion_keeps_it(revision_client):
    client, http = revision_client
    client.tables['knowledge_base_v1'][0]['review_status'] = 'deleting'
    client.tables['knowledge_base_modifications'] = [{
        'id': 1, 'kb_id': 'KB-001', 'question_wiki_id': 'KB-001',
        'change_type': 'delete', 'record_scope': 'formal',
    }]

    response = http.post('/api/kb/update', json={
        'question_wiki_id': 'KB-001',
        'answer': '删除前最后修改后的答案',
    })

    assert response.status_code == 200, response.get_json()
    row = next(item for item in client.tables['knowledge_base_v1'] if item['question_wiki_id'] == 'KB-001')
    assert (row['review_status'], row['answer']) == ('modifying', '删除前最后修改后的答案')
    logs = [item for item in client.tables['knowledge_base_modifications'] if item['kb_id'] == 'KB-001']
    assert [item['change_type'] for item in logs] == ['delete', 'edit']

    completed = http.post('/api/kb/complete_revision')

    assert completed.status_code == 200, completed.get_json()
    assert completed.get_json()['deleted_count'] == 0
    row = next(item for item in client.tables['knowledge_base_v1'] if item['question_wiki_id'] == 'KB-001')
    assert (row['review_status'], row['answer']) == ('unadjusted', '删除前最后修改后的答案')


def test_batch_editing_deleting_item_changes_status_and_completion_keeps_it(revision_client):
    client, http = revision_client
    client.tables['knowledge_base_v1'][0]['review_status'] = 'deleting'
    client.tables['knowledge_base_modifications'] = [{
        'id': 1, 'kb_id': 'KB-001', 'question_wiki_id': 'KB-001',
        'change_type': 'delete', 'record_scope': 'formal',
    }]

    response = http.post('/api/kb/batch-update', json={
        'ids': ['KB-001'],
        'operations': [{'field': 'question_type', 'value': '售后'}],
    })

    assert response.status_code == 200, response.get_json()
    row = next(item for item in client.tables['knowledge_base_v1'] if item['question_wiki_id'] == 'KB-001')
    assert (row['review_status'], row['question_type']) == ('modifying', '售后')
    logs = [item for item in client.tables['knowledge_base_modifications'] if item['kb_id'] == 'KB-001']
    assert [item['change_type'] for item in logs] == ['delete', 'edit']

    completed = http.post('/api/kb/complete_revision')

    assert completed.status_code == 200, completed.get_json()
    assert completed.get_json()['deleted_count'] == 0
    row = next(item for item in client.tables['knowledge_base_v1'] if item['question_wiki_id'] == 'KB-001')
    assert (row['review_status'], row['question_type']) == ('unadjusted', '售后')


def test_noop_edit_does_not_cancel_pending_deletion(revision_client):
    client, http = revision_client
    client.tables['knowledge_base_v1'][0]['review_status'] = 'deleting'
    client.tables['knowledge_base_modifications'] = [{
        'id': 1, 'kb_id': 'KB-001', 'question_wiki_id': 'KB-001',
        'change_type': 'delete', 'record_scope': 'formal',
    }]

    response = http.post('/api/kb/update', json={
        'question_wiki_id': 'KB-001',
        'answer': '请按说明书清洁。',
    })

    assert response.status_code == 200, response.get_json()
    assert response.get_json()['no_change'] is True
    row = next(item for item in client.tables['knowledge_base_v1'] if item['question_wiki_id'] == 'KB-001')
    assert row['review_status'] == 'deleting'
    assert len(client.tables['knowledge_base_modifications']) == 1
