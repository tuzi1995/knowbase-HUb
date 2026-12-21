import csv
import io

import pytest

import server


class ExportResponse:
    status_code = 200
    text = 'Success'
    headers = {}

    def __init__(self, rows):
        self.rows = rows

    def json(self):
        return self.rows


class MemoryExportClient:
    def __init__(self):
        self.last_select_all_options = None
        self.rows = [
            {
                'question_wiki_id': 'KB-A',
                'question': '扫地机毛发问题',
                'answer': '清理主刷',
                'product_name': 'G30',
                'product_category_name': '扫地机',
                'similar_questions': ['毛发吸不进去'],
                'image_urls': ['https://img.example/a.png'],
                'video_urls': [],
                'file_urls': [],
                'link_url': None,
                'review_status': 'modifying',
            },
            {
                'question_wiki_id': 'KB-B',
                'question': '洗地机污水问题',
                'answer': '清理污水箱',
                'product_name': 'W20',
                'product_category_name': '洗地机',
                'similar_questions': ['污水箱异味'],
                'image_urls': [],
                'video_urls': [],
                'file_urls': [],
                'link_url': None,
                'review_status': 'unadjusted',
            },
        ]

    def select_all(self, table, filters=None, columns='*', **kwargs):
        self.last_select_all_options = kwargs
        if table == 'knowledge_base_v1':
            rows = [dict(row) for row in self.rows]
            for field, expression in (filters or {}).items():
                if field == 'review_status' and str(expression).startswith('in.('):
                    statuses = str(expression)[4:-1].replace('"', '').split(',')
                    rows = [row for row in rows if row.get(field) in statuses]
                elif field == 'question_wiki_id' and str(expression).startswith('in.('):
                    ids = str(expression)[4:-1].replace('"', '').split(',')
                    rows = [row for row in rows if row.get(field) in ids]
            if columns != '*':
                fields = [field.strip() for field in columns.split(',')]
                rows = [{field: row.get(field) for field in fields if field in row} for row in rows]
            return rows
        if table == 'kb_tags':
            return [{'id': 1, 'name': '常见问题'}, {'id': 2, 'name': '售后'}]
        if table == 'kb_item_tags':
            return [
                {'question_wiki_id': 'KB-A', 'tag_id': 1},
                {'question_wiki_id': 'KB-B', 'tag_id': 2},
            ]
        return []


@pytest.fixture
def export_api(monkeypatch):
    client = MemoryExportClient()
    monkeypatch.setattr(server, 'get_supabase_client', lambda: client)
    monkeypatch.setattr(server, '_formal_release_filter_enabled', lambda: False)
    monkeypatch.setattr(server, '_build_kb_mapping_tag_index', lambda _mapping: {'test': True})
    monkeypatch.setattr(
        server,
        '_mapping_categories_for_product_value',
        lambda product, index=None: ['扫地机映射'] if product == 'G30' else ['洗地机映射'],
    )
    monkeypatch.setattr(server, 'get_model_mappings', lambda: {})
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', True)
    return client, server.app.test_client()


def _csv_rows(response):
    text = response.get_data(as_text=True).lstrip('\ufeff')
    return list(csv.DictReader(io.StringIO(text)))


def test_export_all_applies_list_filters_before_selecting_columns(export_api):
    _client, http = export_api
    response = http.post('/api/kb/export', json={
        'table': 'knowledge_base_v1',
        'product_categories': ['扫地机'],
        'similar_question': '毛发 吸不进去',
        'url': 'img.example',
        'review_status': 'modifying',
        'tagNames': ['常见问题'],
        'tagMode': 'AND',
        'mappingCategory': '扫地机映射',
        'local_draft_ids': ['KB-A'],
        'columns': 'question_wiki_id,question',
    })

    assert response.status_code == 200
    rows = _csv_rows(response)
    assert rows == [{'question_wiki_id': 'KB-A', 'question': '扫地机毛发问题'}]


def test_export_selected_uses_only_the_checked_ids(export_api):
    _client, http = export_api
    response = http.post('/api/kb/export', json={
        'table': 'knowledge_base_v1',
        'ids': ['KB-B'],
        'columns': 'question_wiki_id,question',
    })

    assert response.status_code == 200
    rows = _csv_rows(response)
    assert rows == [{'question_wiki_id': 'KB-B', 'question': '洗地机污水问题'}]


def test_export_all_includes_creating_rows_from_the_management_table(export_api, monkeypatch):
    client, http = export_api
    client.rows.append({
        'question_wiki_id': 'KB-C',
        'question': '新增中的知识',
        'review_status': 'creating',
    })
    client.rows.append({
        'question_wiki_id': 'KB-D',
        'question': '删除中的知识',
        'review_status': 'deleting',
    })
    monkeypatch.setattr(server, '_formal_release_filter_enabled', lambda: True)

    response = http.post('/api/kb/export', json={
        'table': 'knowledge_base_v1',
        'review_status': 'creating,modifying,deleting',
        'columns': 'question_wiki_id,review_status',
    })

    assert response.status_code == 200
    rows = _csv_rows(response)
    assert {row['review_status'] for row in rows} == {'creating', 'modifying', 'deleting'}
    assert client.last_select_all_options['use_formal'] is False
