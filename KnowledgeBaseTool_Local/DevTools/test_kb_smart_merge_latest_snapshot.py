import io
import json

import pandas as pd

import server


def test_smart_merge_uses_changed_fields_for_sparse_export_snapshot():
    item = {
        'before': {'answer': '旧答案'},
        'after': {'question': '怎么处理？'},
        'changed_fields': ['answer'],
    }

    assert server._smart_merge_has_exported_content_change(item) is True


def test_smart_merge_normalizes_top_level_changed_fields_for_sparse_snapshot():
    item = server._normalize_mod_record({
        'id': 'sparse-top-level',
        'kb_id': 'KB-SPARSE-TOP-LEVEL',
        'change_type': 'edit',
        'changed_fields': '["answer"]',
        'change_meta': json.dumps({
            'before': {'question': '怎么处理？'},
            'after': {'question': '怎么处理？'},
        }, ensure_ascii=False),
    })

    assert item['changed_fields'] == ['answer']
    assert server._smart_merge_has_exported_content_change(item) is True


def test_smart_merge_retains_sparse_after_snapshot_shape_after_legacy_normalization():
    item = server._normalize_mod_record({
        'id': 'sparse-range-snapshot',
        'kb_id': 'KB-SPARSE-RANGE',
        'change_type': 'edit',
        'change_meta': json.dumps({
            'source_code': 'knowledge_base',
            'changed_fields': ['answer'],
        }, ensure_ascii=False),
        'question': '怎么处理？',
        'answer': '新答案',
        'after': {'answer': '新答案'},
    })

    assert item['_after_snapshot_fields_present'] == ['answer']
    assert 'question' not in item['after']
    assert item['after']['answer'] == '新答案'


def test_smart_merge_ignores_sparse_category_and_tag_changes():
    item = {
        'before': {'product_category_name': '清洁电器', 'kb_tags': ['旧标签']},
        'after': {'product_category_name': '扫地机', 'kb_tags': ['新标签']},
        'changed_fields': ['product_category_name', 'kb_tags'],
    }

    assert server._smart_merge_has_exported_content_change(item) is False


class _SmartMergeReplayClient:
    def __init__(self, modifications, current_rows):
        self.modifications = modifications
        self.current_rows = current_rows

    def select_all(self, table, **kwargs):
        if table == 'knowledge_base_modifications':
            return list(self.modifications)
        if table == 'knowledge_base_v1':
            return list(self.current_rows)
        raise AssertionError(table)


def test_smart_merge_exports_formal_v1_row_without_released_associations(monkeypatch):
    wiki_id = 'KB-WITHOUT-RELEASED-ASSOCIATIONS'
    modification = {
        'id': 1,
        'kb_id': wiki_id,
        'change_type': 'create',
        'source_code': 'knowledge_base',
        'modification_time': '2026-12-08T10:00:00+08:00',
        'after': {'question': '怎么处理？', 'answer': '新增时的答案'},
    }
    current = {
        'question_wiki_id': wiki_id,
        'question': '怎么处理？',
        'answer': 'V1 当前的答案',
        'content_version': 1,
    }

    class Client(_SmartMergeReplayClient):
        def select_all(self, table, *, use_formal=True, **kwargs):
            if table == 'knowledge_base_v1':
                assert kwargs['filters']['kb_scope'] == 'eq.formal'
                if use_formal:
                    return []
            return super().select_all(table, **kwargs)

    replay_client = Client([modification], [current])
    monkeypatch.setattr(server, 'get_supabase_client', lambda: replay_client)
    monkeypatch.setattr(server, '_formal_release_filter_enabled', lambda: True)
    monkeypatch.setattr(server, '_get_archived_mod_keys', lambda: set())

    with server.app.test_request_context('/api/kb/modifications/smart_merge_export'):
        result = server.export_kb_modifications_smart_merge.__wrapped__()

    response, status = result if isinstance(result, tuple) else (result, result.status_code)
    assert status == 200, response.get_json(silent=True)
    response.direct_passthrough = False
    frame = pd.read_excel(io.BytesIO(response.get_data()))
    assert frame[['操作', '问题编号', '答案']].to_dict('records') == [
        {'操作': '增加', '问题编号': wiki_id, '答案': 'V1 当前的答案'},
    ]


def test_smart_merge_stops_when_current_row_and_delete_snapshot_are_missing(monkeypatch):
    wiki_id = 'ICWIKI202611250001'
    old_answer = '初始新增答案：检查固件并重启扫地机。'
    latest_answer = '最新修改答案：按错误码 27-5/6、27-7/8、27-9/10/11 分场景检查拖地模组。'
    modifications = [
        {
            'id': 'create-1',
            'kb_id': wiki_id,
            'question_wiki_id': wiki_id,
            'change_type': 'create',
            'source_code': 'system_migration',
            'modification_time': '2026-11-25T10:43:25+08:00',
            'change_meta': json.dumps({
                'after': {
                    'question': '错误 27-请检查拖地模组是否卡入异物',
                    'answer': old_answer,
                    'answer_type': '视频',
                    'video_urls': ['https://example.invalid/old.mp4'],
                    'products': 'G30S Ultra',
                },
            }, ensure_ascii=False),
        },
        {
            'id': 'edit-1',
            'kb_id': wiki_id,
            'question_wiki_id': wiki_id,
            'change_type': 'edit',
            'source_code': 'system_migration',
            'modification_time': '2026-11-25T11:25:39+08:00',
            'change_meta': json.dumps({
                'before': {'answer': old_answer},
                'after': {
                    'question': '错误 27-请检查拖地模组是否卡入异物',
                    'answer': latest_answer,
                    'answer_type': '文本',
                    'video_urls': None,
                    'products': 'G30S Ultra',
                },
            }, ensure_ascii=False),
        },
    ]
    replay_client = _SmartMergeReplayClient(modifications, current_rows=[])
    monkeypatch.setattr(server, 'get_supabase_client', lambda: replay_client)
    monkeypatch.setattr(server, '_get_archived_mod_keys', lambda: set())

    with server.app.test_request_context('/api/kb/modifications/smart_merge_export'):
        response, status = server.export_kb_modifications_smart_merge.__wrapped__()

    assert status == 409
    payload = response.get_json()
    assert payload['success'] is False
    assert payload['repair_required'] is True
    assert wiki_id in payload['question_wiki_ids']
    assert '没有完整的删除前快照' in payload['message']


def test_smart_merge_range_stops_on_sparse_top_level_after_snapshot(monkeypatch):
    wiki_id = 'KB-SPARSE-TOP-LEVEL-AFTER'
    modification = {
        'id': 8,
        'kb_id': wiki_id,
        'question_wiki_id': wiki_id,
        'change_type': 'edit',
        'source_code': 'knowledge_base',
        'modification_time': '2026-12-03T11:00:00+08:00',
        'changed_fields': ['answer'],
        'before': {'answer': '旧答案'},
        'after': {'answer': '新答案'},
        'change_meta': json.dumps({'source_code': 'knowledge_base'}, ensure_ascii=False),
    }
    current = {
        'question_wiki_id': wiki_id,
        'question': '怎么处理？',
        'answer': '新答案',
        'content_version': 4,
    }
    replay_client = _SmartMergeReplayClient([modification], [current])
    monkeypatch.setattr(server, 'get_supabase_client', lambda: replay_client)
    monkeypatch.setattr(server, '_get_archived_mod_keys', lambda: set())

    with server.app.test_request_context(
        '/api/kb/modifications/smart_merge_export'
        '?start_time=2026-12-01T00:00:00%2B08:00'
        '&end_time=2026-12-03T23:59:59%2B08:00&range_snapshot=1'
    ):
        result = server.export_kb_modifications_smart_merge.__wrapped__()

    response, status = result if isinstance(result, tuple) else (result, 200)
    payload = response.get_json()
    assert status == 409
    assert payload['success'] is False
    assert payload['question_wiki_ids'] == [wiki_id]
    assert 'after 快照不完整' in payload['message']


def test_smart_merge_ignores_newer_category_only_edit(monkeypatch):
    wiki_id = 'KB-CATEGORY-ONLY'
    current = {
        'question_wiki_id': wiki_id,
        'question': '怎么清洁滤网？',
        'answer': '取下滤网清洗。',
        'product_name': 'G30',
        'content_version': 3,
    }
    modifications = [
        {
            'id': 3,
            'kb_id': wiki_id,
            'question_wiki_id': wiki_id,
            'change_type': 'edit',
            'source_code': 'knowledge_base',
            'modification_time': '2026-12-08T12:00:00+08:00',
            'change_meta': json.dumps({
                'before': {'answer': '清洁滤网。'},
                'after': {'answer': '取下滤网清洗。'},
                'changed_fields': ['answer'],
            }, ensure_ascii=False),
        },
        {
            'id': 4,
            'kb_id': wiki_id,
            'question_wiki_id': wiki_id,
            'change_type': 'edit',
            'source_code': 'knowledge_base',
            'modification_time': '2026-12-08T13:00:00+08:00',
            'change_meta': json.dumps({
                'before': {'product_category_name': '扫地机'},
                'after': {'product_category_name': '清洁电器'},
                'changed_fields': ['product_category_name'],
            }, ensure_ascii=False),
        },
    ]
    replay_client = _SmartMergeReplayClient(modifications, current_rows=[current])
    monkeypatch.setattr(server, 'get_supabase_client', lambda: replay_client)
    monkeypatch.setattr(server, '_get_archived_mod_keys', lambda: set())

    with server.app.test_request_context('/api/kb/modifications/smart_merge_export'):
        response = server.export_kb_modifications_smart_merge.__wrapped__()
    response.direct_passthrough = False
    frame = pd.read_excel(io.BytesIO(response.get_data()))

    row = frame.loc[frame['问题编号'] == wiki_id].iloc[0]
    assert row['操作'] == '修改'
    assert row['答案'] == '取下滤网清洗。'


def test_historical_snapshot_reconstructs_sparse_matrix_event_through_later_edit():
    fields = ['question', 'answer', 'if_bm25']
    events = [
        {'base_version': 1, 'committed_version': 2, 'changed_fields': ['products'],
         'before': {'products': 'A'}, 'after': {'products': 'A,B'}},
        {'base_version': 2, 'committed_version': 3, 'changed_fields': ['answer'],
         'before': {'answer': 'historical'}, 'after': {'answer': 'current'}},
    ]
    current = {'content_version': 3, 'question': 'Q', 'answer': 'current', 'if_bm25': None, 'product_name': 'A,B'}
    snapshot = server._resolve_kb_version_snapshot(2, current, events, fields)
    assert snapshot == {'question': 'Q', 'answer': 'historical', 'if_bm25': None, 'products': 'A,B'}


def test_historical_snapshot_rejects_missing_version_link():
    assert server._resolve_kb_version_snapshot(2, {
        'content_version': 4, 'question': 'current', 'product_name': 'B',
    }, [{'base_version': 3, 'committed_version': 4, 'changed_fields': ['question'],
         'before': {'question': 'old'}, 'after': {'question': 'current'}}], ['question']) is None
