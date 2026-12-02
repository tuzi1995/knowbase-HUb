import json
import sys
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'KnowledgeBaseTool_Local'))

import server


class _ArchiveSearchClient:
    def __init__(self):
        self.tables = {
            'archive_batch': [
                {'id': 10, 'batch_name': '2026-11-27 秋季归档', 'created_at': '2026-11-27T08:00:00'},
                {'id': 11, 'batch_name': '旧版归档', 'created_at': '2026-11-20T08:00:00'},
            ],
            'archive_record': [
                {
                    'id': 100,
                    'batch_id': 10,
                    'modify_time': '2026-11-27T09:00:00',
                    'record_json': json.dumps({
                        'question_wiki_id': 'KB-100',
                        'before': {'question': '旧问题', 'answer': '旧答案', 'products': ['S7']},
                        'after': {'question': '如何清理 S8 Pro？', 'answer': '请用软布清理。', 'products': ['S8 Pro']},
                    }, ensure_ascii=False),
                },
                {
                    'id': 101,
                    'batch_id': 10,
                    'modify_time': '2026-11-27T08:30:00',
                    'record_json': json.dumps({
                        'question_wiki_id': 'KB-101',
                        'question': '保修期多久？',
                        'answer': '保修期为两年。',
                        'products': 'A10, A20',
                    }, ensure_ascii=False),
                },
                {
                    'id': 102,
                    'batch_id': 11,
                    'modify_time': '2026-11-20T08:30:00',
                    'record_json': json.dumps({
                        'question_wiki_id': 'KB-102',
                        'question': '如何充电？',
                        'answer': '使用原装充电器。',
                        'products': ['C1'],
                    }, ensure_ascii=False),
                },
            ],
        }

    def select_all(self, table, **_kwargs):
        return list(self.tables.get(table, []))


def test_archive_search_matches_batch_question_answer_and_model_with_batch_metadata():
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    fake = _ArchiveSearchClient()
    with (
        patch.object(server, 'is_supabase_archives_enabled', return_value=True),
        patch.object(server, '_supabase_table_exists', return_value=True),
        patch.object(server, 'get_supabase_client', return_value=fake),
    ):
        client = server.app.test_client()

        model_response = client.get('/api/archives/search?q=S8%20Pro')
        assert model_response.status_code == 200
        model_payload = model_response.get_json()
        assert model_payload['total'] == 1
        model_result = model_payload['data'][0]
        assert model_result['question_wiki_id'] == 'KB-100'
        assert model_result['question'] == '如何清理 S8 Pro？'
        assert model_result['answer'] == '请用软布清理。'
        assert model_result['products'] == ['S8 Pro']
        assert model_result['batch_name'] == '2026-11-27 秋季归档'
        assert model_result['batch_created_at'].endswith('Z')

        answer_response = client.get('/api/archives/search?q=两年')
        assert answer_response.get_json()['data'][0]['question_wiki_id'] == 'KB-101'

        # The previous snapshot remains searchable, while the result displays
        # the latest archived (after) question and answer.
        before_response = client.get('/api/archives/search?q=旧问题')
        before_result = before_response.get_json()['data'][0]
        assert before_result['question_wiki_id'] == 'KB-100'
        assert before_result['question'] == '如何清理 S8 Pro？'
        assert before_result['answer'] == '请用软布清理。'

        batch_response = client.get('/api/archives/search?q=秋季归档')
        batch_payload = batch_response.get_json()
        assert batch_payload['total'] == 2
        assert {row['question_wiki_id'] for row in batch_payload['data']} == {'KB-100', 'KB-101'}

        first_page = client.get('/api/archives/search?q=归档&page=1&pageSize=1').get_json()
        second_page = client.get('/api/archives/search?q=归档&page=2&pageSize=1').get_json()
        assert first_page['total'] == 3
        assert first_page['page'] == 1 and len(first_page['data']) == 1
        assert second_page['page'] == 2 and len(second_page['data']) == 1
        assert first_page['data'][0]['archive_record_id'] != second_page['data'][0]['archive_record_id']


def test_archive_search_rejects_blank_query():
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    response = server.app.test_client().get('/api/archives/search?q=%20%20')
    assert response.status_code == 400
    assert response.get_json()['success'] is False
