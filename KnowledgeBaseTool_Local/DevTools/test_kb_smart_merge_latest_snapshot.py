import io
import json

import pandas as pd

import server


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


def test_smart_merge_uses_latest_edit_snapshot_when_current_row_is_missing(monkeypatch):
    wiki_id = 'ICWIKI202611250001'
    old_answer = '初始新增答案：检查固件并重启扫地机。'
    latest_answer = '最新修改答案：按错误码 27-5/6、27-7/8、27-9/10/11 分场景检查拖地模组。'
    modifications = [
        {
            'id': 'create-1',
            'kb_id': wiki_id,
            'question_wiki_id': wiki_id,
            'change_type': 'create',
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
        response = server.export_kb_modifications_smart_merge.__wrapped__()
    response.direct_passthrough = False
    frame = pd.read_excel(io.BytesIO(response.get_data()))

    row = frame.loc[frame['问题编号'] == wiki_id].iloc[0]
    assert row['操作'] == '修改'
    assert row['答案'] == latest_answer
    assert row['答案类型'] == '文本'
    assert pd.isna(row['视频链接'])
