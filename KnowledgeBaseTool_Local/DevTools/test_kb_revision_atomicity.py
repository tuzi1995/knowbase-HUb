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


def test_item_tag_endpoint_does_not_write_a_content_audit(revision_client):
    client, http = revision_client
    original = deepcopy(client.tables)
    client.failure_table = 'knowledge_base_modifications'

    response = http.put('/api/kb/item/tags', json={
        'libraryType': 'current', 'question_wiki_id': 'KB-001', 'tagNames': ['事务标签'],
    })

    assert response.status_code == 200
    assert client.tables['knowledge_base_modifications'] == original['knowledge_base_modifications']
    assert client.tables['knowledge_base_v1'] == original['knowledge_base_v1']
    assert client.tables['kb_item_tags'] != original['kb_item_tags']


def test_item_tag_endpoint_changes_only_tag_mapping(revision_client):
    client, http = revision_client

    response = http.put('/api/kb/item/tags', json={
        'libraryType': 'current', 'question_wiki_id': 'KB-001', 'tagNames': ['新标签'],
    })

    assert response.status_code == 200, response.get_json()
    row = next(item for item in client.tables['knowledge_base_v1'] if item['question_wiki_id'] == 'KB-001')
    assert row['content_version'] == 1
    assert row['review_status'] == 'unadjusted'
    assert client.tables['knowledge_base_modifications'] == []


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


def test_compare_merge_commits_primary_edit_and_delete_mark_together(revision_client):
    client, http = revision_client
    response = http.post('/api/kb/compare/commit', json={
        'question_wiki_id': 'KB-001',
        'question': '合并后的问题',
        'answer': '合并后的答案',
        'expected_versions': {'KB-001': 1, 'KB-002': 1},
        'delete_ids': ['KB-002'],
        'operation_id': 'kb-compare-success',
        'change_source': '知识对比',
    })

    assert response.status_code == 200, response.get_json()
    primary = next(row for row in client.tables['knowledge_base_v1'] if row['question_wiki_id'] == 'KB-001')
    secondary = next(row for row in client.tables['knowledge_base_v1'] if row['question_wiki_id'] == 'KB-002')
    assert (primary['question'], primary['answer'], primary['content_version']) == ('合并后的问题', '合并后的答案', 2)
    assert secondary['review_status'] == 'deleting'
    assert [row['change_type'] for row in client.tables['knowledge_base_modifications']] == ['edit', 'delete']


def test_compare_merge_rolls_back_primary_edit_when_delete_audit_fails(revision_client, monkeypatch):
    client, http = revision_client
    original = deepcopy(client.tables)
    insert = client.insert
    audit_writes = 0

    def fail_second_audit_write(table, data, **kwargs):
        nonlocal audit_writes
        if table == 'knowledge_base_modifications':
            audit_writes += 1
            if audit_writes == 2:
                return FakeResponse(500, text='simulated delete audit failure')
        return insert(table, data, **kwargs)

    monkeypatch.setattr(client, 'insert', fail_second_audit_write)

    response = http.post('/api/kb/compare/commit', json={
        'question_wiki_id': 'KB-001',
        'answer': '合并后的答案',
        'expected_versions': {'KB-001': 1, 'KB-002': 1},
        'delete_ids': ['KB-002'],
        'operation_id': 'kb-compare-failure',
        'change_source': '知识对比',
    })

    assert response.status_code == 500, response.get_json()
    assert audit_writes == 2
    assert client.tables == original


def test_compare_merge_rejects_stale_secondary_before_any_write(revision_client):
    client, http = revision_client
    original = deepcopy(client.tables)

    response = http.post('/api/kb/compare/commit', json={
        'question_wiki_id': 'KB-001',
        'answer': '合并后的答案',
        'expected_versions': {'KB-001': 1, 'KB-002': 9},
        'delete_ids': ['KB-002'],
        'operation_id': 'kb-compare-stale',
        'change_source': '知识对比',
    })

    assert response.status_code == 409, response.get_json()
    assert client.tables == original


def test_compare_merge_rolls_back_edit_when_selected_tag_write_fails(revision_client, monkeypatch):
    client, http = revision_client
    original = deepcopy(client.tables)
    monkeypatch.setattr(server, '_kb_batch_fetch_tags_by_id', lambda *_args, **_kwargs: {'KB-001': []})
    monkeypatch.setattr(server, '_kb_batch_replace_tags', lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError('tag failure')))

    response = http.post('/api/kb/compare/commit', json={
        'question_wiki_id': 'KB-001',
        'answer': '合并后的答案',
        'kb_tags': ['新标签'],
        'expected_versions': {'KB-001': 1},
        'delete_ids': [],
        'operation_id': 'kb-compare-tag-failure',
        'change_source': '知识对比',
    })

    assert response.status_code == 500, response.get_json()
    assert client.tables == original


def test_duplicate_completion_accepts_only_receipt_from_bound_actual_save(revision_client):
    client, http = revision_client
    with server.app.app_context():
        server.db.create_all()
        task = server.KBDuplicateCheckTask(
            task_id='test-duplicate-real-save', username='', library='knowledge_base_v1',
            status='pending_action', stage='completed', question='Q', answer='A',
            human_decision='update_existing', selected_source_ids_json='["KB-001"]',
        )
        server.db.session.merge(task)
        server.db.session.commit()
    try:
        unrelated = http.post('/api/kb/update', json={
            'question_wiki_id': 'KB-002', 'answer': 'unrelated', 'base_version': 1,
            'duplicate_check_task_id': task.task_id,
        })
        assert unrelated.status_code == 409
        saved = http.post('/api/kb/update', json={
            'question_wiki_id': 'KB-001', 'answer': 'bound save', 'base_version': 1,
            'operation_id': 'duplicate-bound-save', 'duplicate_check_task_id': task.task_id,
        })
        assert saved.status_code == 200, saved.get_json()
        receipt = saved.get_json()['duplicate_check_save_receipt']
        rejected = http.post('/api/kb/duplicate-check/complete-after-save', json={
            'task_id': task.task_id, 'question_wiki_id': 'KB-002', 'save_receipt': receipt,
        })
        assert rejected.status_code == 409
        completed = http.post('/api/kb/duplicate-check/complete-after-save', json={
            'task_id': task.task_id, 'question_wiki_id': 'KB-001', 'save_receipt': receipt,
        })
        assert completed.status_code == 200, completed.get_json()
        with server.app.app_context():
            assert server.db.session.get(server.KBDuplicateCheckTask, task.task_id).status == 'done'
    finally:
        with server.app.app_context():
            server.KBDuplicateCheckTask.query.filter_by(task_id=task.task_id).delete()
            server.db.session.commit()
