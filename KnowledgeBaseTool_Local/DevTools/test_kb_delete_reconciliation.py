import sys
from pathlib import Path
from copy import deepcopy
from unittest.mock import patch

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server
from DevTools import reconcile_deleting_kb_modifications as recovery


class Response:
    def __init__(self, rows=None, status_code=200, text=''):
        self.rows = rows or []
        self.status_code = status_code
        self.text = text

    def json(self):
        return self.rows


class DeleteClient:
    def __init__(self):
        self.row = {
            'question_wiki_id': 'KB-DELETE-1',
            'question': '测试问题',
            'answer': '测试答案',
            'review_status': 'modifying',
            'kb_scope': 'formal',
            'content_version': 1,
        }
        self.status_writes = []
        self._defer_commit = False

    def select_all(self, table, **kwargs):
        if table == 'knowledge_base_v1':
            return [dict(self.row)]
        return []

    def update(self, table, data, filters, returning=False):
        assert table == 'knowledge_base_v1'
        self.status_writes.append(data['review_status'])
        self.row.update(data)
        return Response([dict(self.row)] if returning else [])

    def insert(self, table, data, **kwargs):
        return Response(status_code=500, text='insert failed')

    def begin_kb_revision_transaction(self):
        self._snapshot = deepcopy(self.row)
        self._defer_commit = True

    def commit_deferred_transaction(self):
        self._defer_commit = False

    def rollback_deferred_transaction(self):
        self.row = self._snapshot
        self._defer_commit = False

    def close(self):
        pass


def test_delete_rolls_back_status_when_modification_insert_fails():
    client = DeleteClient()
    with patch.object(server, 'get_supabase_client', return_value=client), patch.object(
        server, '_activity_archive_require_immediate_persistence'
    ), patch.object(
        server, '_supabase_insert_drop_unknown_columns', return_value=Response(status_code=500, text='insert failed')
    ), server.app.test_request_context('/api/kb/delete', method='POST', json={'ids': ['KB-DELETE-1']}):
        response, status = server.delete_kb_item.__wrapped__()

    assert status == 500
    assert response.get_json()['code'] == 'delete_modification_write_failed'
    assert client.status_writes == ['deleting']
    assert client.row['review_status'] == 'modifying'


class RecoveryClient:
    def __init__(self):
        self.tables = {
            'knowledge_base_v1': [
                {'question_wiki_id': 'KB-MISSING', 'review_status': 'deleting', 'question': 'Q', 'answer': 'A'},
                {'question_wiki_id': 'KB-LOGGED', 'review_status': 'deleting', 'question': 'Q2', 'answer': 'A2'},
            ],
            'knowledge_base_modifications': [
                {'kb_id': 'KB-LOGGED', 'change_type': 'delete'},
            ],
        }

    def select_all(self, table, **kwargs):
        rows = self.tables[table]
        if table == 'knowledge_base_v1':
            rows = [row for row in rows if row['review_status'] == 'deleting']
        return [dict(row) for row in rows]


def test_recovery_selects_only_deleting_rows_without_delete_logs():
    rows = recovery.collect_missing_delete_logs(RecoveryClient())
    assert [row['question_wiki_id'] for row in rows] == ['KB-MISSING']
    records = recovery.build_recovery_records(rows, 'operator')
    assert records[0]['change_type'] == 'delete'
    assert records[0]['kb_id'] == 'KB-MISSING'
    assert records[0]['record_scope'] == 'formal'


def test_delete_client_initialization_failure_returns_json_not_html():
    original_testing = server.app.config.get('TESTING')
    original_login_disabled = server.app.config.get('LOGIN_DISABLED')
    server.app.config.update(TESTING=False, LOGIN_DISABLED=True)
    try:
        with patch.object(
            server,
            'get_supabase_client',
            side_effect=RuntimeError('database client unavailable'),
        ):
            response = server.app.test_client().post(
                '/api/kb/delete',
                json={'ids': ['KB-DELETE-1']},
            )
    finally:
        server.app.config.update(
            TESTING=original_testing,
            LOGIN_DISABLED=original_login_disabled,
        )

    assert response.status_code == 500
    assert response.is_json
    payload = response.get_json()
    assert payload['success'] is False
    assert payload['message'] == 'database client unavailable'
