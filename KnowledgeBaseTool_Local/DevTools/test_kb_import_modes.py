import csv
import io
from copy import deepcopy

import pytest

import server


class ImportResponse:
    def __init__(self, status_code=200, data=None, text='', total=None):
        self.status_code = status_code
        self.data = data if data is not None else []
        self.text = text
        self.headers = {'Content-Range': f'0-0/{total}'} if total is not None else {}

    def json(self):
        return self.data


class MemoryImportClient:
    def __init__(self, fail_first_insert=False):
        self.tables = {
            'knowledge_base_v1': [
                {
                    'question_wiki_id': 'KB-EXISTING',
                    'question': '旧问题',
                    'answer': '旧答案',
                    'review_status': 'deleting',
                    'kb_scope': 'formal',
                },
            ],
            'kb_scores': [{'id': 1, 'kb_id': 'KB-EXISTING', 'score': 88}],
        }
        self.fail_first_insert = fail_first_insert

    @staticmethod
    def _matches(row, filters):
        for field, expression in (filters or {}).items():
            value = str(expression or '')
            if value == 'not.is.null' and row.get(field) is None:
                return False
            if value == 'is.null' and row.get(field) is not None:
                return False
            if value.startswith('in.(') and value.endswith(')'):
                values = [item.strip().strip('"') for item in value[4:-1].split(',')]
                if str(row.get(field)) not in values:
                    return False
        return True

    def select_all(self, table, filters=None, order_by=None, order_dir='asc', columns='*', **kwargs):
        rows = [dict(row) for row in self.tables.get(table, []) if self._matches(row, filters)]
        if order_by:
            rows.sort(key=lambda row: str(row.get(order_by) or ''), reverse=order_dir == 'desc')
        if columns != '*':
            requested = [field.strip() for field in columns.split(',')]
            rows = [{key: row.get(key) for key in requested if key in row} for row in rows]
        return rows

    def select(self, table, page=1, page_size=1000, filters=None, columns='*', **kwargs):
        rows = self.select_all(table, filters=filters, columns=columns)
        selected = rows[(page - 1) * page_size: page * page_size]
        return ImportResponse(data=selected, total=len(rows))

    def delete(self, table, filters):
        rows = self.tables.setdefault(table, [])
        self.tables[table] = [row for row in rows if not self._matches(row, filters)]
        return ImportResponse()

    def insert(self, table, data, **kwargs):
        if self.fail_first_insert:
            self.fail_first_insert = False
            return ImportResponse(500, text='simulated import failure')
        rows = data if isinstance(data, list) else [data]
        self.tables.setdefault(table, []).extend(deepcopy(rows))
        return ImportResponse(201, data=rows)

    def upsert(self, table, data, on_conflict=None):
        rows = data if isinstance(data, list) else [data]
        target = self.tables.setdefault(table, [])
        for row in rows:
            conflict_value = row.get(on_conflict) if on_conflict else None
            existing = next((item for item in target if on_conflict and item.get(on_conflict) == conflict_value), None)
            if existing:
                existing.update(deepcopy(row))
            else:
                target.append(deepcopy(row))
        return ImportResponse(200, data=rows)

    def update(self, table, data, filters, returning=False):
        updated = []
        for row in self.tables.setdefault(table, []):
            if self._matches(row, filters):
                row.update(deepcopy(data))
                updated.append(dict(row))
        return ImportResponse(200 if updated else 404, data=updated if returning else [])


def _csv_file(rows):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return io.BytesIO(output.getvalue().encode('utf-8'))


@pytest.fixture
def import_api(monkeypatch):
    client = MemoryImportClient()
    monkeypatch.setattr(server, 'get_supabase_client', lambda: client)
    monkeypatch.setattr(server, '_supabase_has_column', lambda *_: True)
    monkeypatch.setattr(server, '_client_count', lambda db, table, **kwargs: len(db.tables.get(table, [])))
    monkeypatch.setattr(server, '_read_v1_sync_rows', lambda db: deepcopy(db.tables['knowledge_base_v1']))
    monkeypatch.setattr(server, 'create_import_snapshot', lambda *args: {'snapshot_id': 'memory-only'})
    monkeypatch.setattr(server, '_write_json_backup', lambda *args, **kwargs: '/memory/backup.json')
    monkeypatch.setattr(server, 'get_all_valid_models', lambda: ({}, set()))
    monkeypatch.setattr(server, 'parse_product_catalog', lambda: {})
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', True)
    return client, server.app.test_client()


def test_append_skips_existing_kb_without_resetting_its_revision_status(import_api):
    client, http = import_api
    response = http.post('/api/kb/import', data={
        'mode': 'append',
        'file': (_csv_file([
            {'question_wiki_id': 'KB-EXISTING', 'question': '新问题', 'answer': '新答案'},
            {'question_wiki_id': 'KB-NEW', 'question': '新增问题', 'answer': '新增答案'},
        ]), 'import.csv'),
    }, content_type='multipart/form-data')

    existing = next(row for row in client.tables['knowledge_base_v1'] if row['question_wiki_id'] == 'KB-EXISTING')
    created = next(row for row in client.tables['knowledge_base_v1'] if row['question_wiki_id'] == 'KB-NEW')
    payload = response.get_json()
    assert response.status_code == 200, payload
    assert existing['review_status'] == 'deleting'
    assert existing['answer'] == '旧答案'
    assert created['review_status'] == 'unadjusted'
    assert payload['stats']['skipped'] == 1
    assert payload['stats']['added'] == 1
    assert payload['details']['skipped_ids'] == ['KB-EXISTING']


def test_overwrite_failure_restores_v1_and_score_cache(import_api):
    client, http = import_api
    original_v1 = deepcopy(client.tables['knowledge_base_v1'])
    original_scores = deepcopy(client.tables['kb_scores'])
    client.fail_first_insert = True

    response = http.post('/api/kb/import', data={
        'mode': 'overwrite',
        'confirm_overwrite': 'true',
        'expected_incoming_count': '1',
        'file': (_csv_file([
            {'question_wiki_id': 'KB-REPLACEMENT', 'question': '替换问题', 'answer': '替换答案'},
        ]), 'import.csv'),
    }, content_type='multipart/form-data')

    payload = response.get_json()
    assert response.status_code == 500, payload
    assert payload['success'] is False
    assert payload['restore']['v1_restore']['success'] is True
    assert payload['restore']['score_restore']['success'] is True
    assert client.tables['knowledge_base_v1'] == original_v1
    assert client.tables['kb_scores'] == original_scores
