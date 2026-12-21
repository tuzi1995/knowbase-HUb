import unittest
from types import SimpleNamespace
from unittest.mock import patch

import server


class KBDuplicateCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
        server.init_db()

    def tearDown(self):
        with server.app.app_context():
            server.KBDuplicateCheckTask.query.filter(
                server.KBDuplicateCheckTask.task_id.like('test-duplicate-%')
            ).delete(synchronize_session=False)
            server.KBDuplicateIndexJob.query.filter(
                server.KBDuplicateIndexJob.job_id.like('test-index-%')
            ).delete(synchronize_session=False)
            server.db.session.commit()

    def _create_task(self, suffix='worker'):
        task = server.KBDuplicateCheckTask(
            task_id=f'test-duplicate-{suffix}',
            username='',
            library='knowledge_base_v1',
            status='running',
            stage='preparing_index',
            question='扫地机吐头发怎么办？',
            answer='清理主刷并检查风道。',
            product_category_name='扫地机',
            product_names_json='["G30"]',
            source_note='test',
            candidates_json='[]',
            analysis_json='{}',
            completed_channels_json='[]',
            failed_stages_json='[]',
        )
        server.db.session.merge(task)
        server.db.session.commit()
        return task

    def test_topic_terms_keep_domain_terms_and_model_codes(self):
        terms = server._kd_topic_terms('G30 主刷吐头发', '请检查风道并清理毛发')

        self.assertIn('G30', terms)
        self.assertIn('主刷', terms)
        self.assertIn('风道', terms)
        self.assertIn('毛发', terms)

    @patch.object(server, '_sm_load_embedding_config', return_value={'model': 'test'})
    @patch.object(server, '_sm_get_embeddings', return_value=[[1.0, 0.0], [0.0, 1.0]])
    @patch.object(server, '_sm_load_cached_embeddings', return_value={
        'intent-empty': [1.0, 0.0],
        'answer-empty': [0.0, 1.0],
        'intent-sweeper': [1.0, 0.0],
        'answer-sweeper': [0.0, 1.0],
        'intent-washer': [1.0, 0.0],
        'answer-washer': [0.0, 1.0],
    })
    def test_retrieval_defaults_blank_categories_and_excludes_other_categories(
        self, _cached, _embeddings, _config,
    ):
        indexes = [
            SimpleNamespace(
                question_wiki_id='KB-EMPTY', index_status='ready', question='扫地机主刷问题',
                answer='清理主刷', similar_questions_json='[]', product_category_name='',
                product_names_json='["G30"]', source_update_time='', intent_cache_key='intent-empty',
                content_cache_keys_json='["answer-empty"]', topic_terms_json='[]',
            ),
            SimpleNamespace(
                question_wiki_id='KB-SWEEPER', index_status='ready', question='扫地机主刷问题',
                answer='清理主刷', similar_questions_json='[]', product_category_name='扫地机',
                product_names_json='["G30"]', source_update_time='', intent_cache_key='intent-sweeper',
                content_cache_keys_json='["answer-sweeper"]', topic_terms_json='[]',
            ),
            SimpleNamespace(
                question_wiki_id='KB-WASHER', index_status='ready', question='扫地机主刷问题',
                answer='清理主刷', similar_questions_json='[]', product_category_name='洗衣机',
                product_names_json='["G30"]', source_update_time='', intent_cache_key='intent-washer',
                content_cache_keys_json='["answer-washer"]', topic_terms_json='[]',
            ),
        ]
        query = SimpleNamespace(filter=lambda *_args: SimpleNamespace(all=lambda: indexes))
        task = SimpleNamespace(
            library='knowledge_base_v1', product_category_name='', product_names_json='["G30"]',
            question='主刷问题', answer='清理主刷', top_k=20,
        )

        with server.app.app_context():
            with patch.object(server.KBDuplicateRetrievalIndex, 'query', query):
                candidates, metadata = server._kd_retrieve_candidates(task)

        self.assertEqual({item['question_wiki_id'] for item in candidates}, {'KB-EMPTY', 'KB-SWEEPER'})
        self.assertEqual(metadata['embedding_error'], '')

    @patch.object(server, '_kd_run_ai_coverage')
    @patch.object(server, '_kd_retrieve_candidates')
    @patch.object(server, '_kd_sync_index', return_value={'embedding_error': 'provider unavailable'})
    def test_worker_stops_when_embedding_is_unavailable(self, _sync, retrieve, _ai):
        with server.app.app_context():
            self._create_task('embedding-failure')
            server._kd_run_task('test-duplicate-embedding-failure')
            task = server.KBDuplicateCheckTask.query.get('test-duplicate-embedding-failure')

        self.assertEqual(task.status, 'failed')
        self.assertIn('Embedding 不可用', task.message)
        retrieve.assert_not_called()
        _ai.assert_not_called()

    def test_ai_contract_rejects_unknown_relationship(self):
        candidates = [{'question_wiki_id': 'ICWIKI001'}]

        with self.assertRaisesRegex(ValueError, '覆盖关系'):
            server._kd_normalize_ai_analysis({
                'relationship': 'maybe_related',
                'recommended_action': 'manual_review',
                'reason': '无法确认',
            }, candidates)

    @patch.object(server, '_kd_run_ai_coverage', side_effect=RuntimeError('AI offline'))
    @patch.object(server, '_kd_retrieve_candidates')
    @patch.object(server, '_kd_sync_index', return_value={'embedding_error': ''})
    def test_worker_keeps_candidates_when_ai_fails(self, _sync, retrieve, _ai):
        candidate = {
            'question_wiki_id': 'ICWIKI001',
            'question': '清扫时毛发吸不进去怎么办？',
            'answer': '清理主刷和风道。',
            'product_category_name': '扫地机',
            'product_names': ['G30'],
            'channels': ['structured'],
            'question_similarity': 0.72,
            'answer_similarity': 0.68,
            'keyword_hits': ['主刷', '风道'],
            'relationship': 'partially_covered',
            'confidence': 0.72,
            'covered_points': ['主刷', '风道'],
            'missing_points': [],
            'conflicts': [],
            'recommended_action': 'manual_review',
            'reason': '等待 AI 覆盖判断',
            'analysis_source': 'heuristic',
        }
        retrieve.return_value = ([candidate], {'embedding_error': '', 'channels': ['structured']})

        with server.app.app_context():
            self._create_task()
            server._kd_run_task('test-duplicate-worker')
            task = server.KBDuplicateCheckTask.query.get('test-duplicate-worker')
            candidates = server._kd_json_load(task.candidates_json, [])
            failed = server._kd_json_load(task.failed_stages_json, [])

        self.assertEqual(task.status, 'partial_failed')
        self.assertEqual(candidates[0]['question_wiki_id'], 'ICWIKI001')
        self.assertIn('ai', failed)

    @patch.object(server, '_kd_spawn_task', return_value=True)
    def test_start_api_persists_valid_input(self, _spawn):
        client = server.app.test_client()
        response = client.post('/api/kb/duplicate-check/start', json={
            'library': 'knowledge_base_v1',
            'question': '扫地机吐头发怎么办？',
            'answer': '请清理主刷。',
            'product_category_name': '扫地机',
            'product_names': ['G30'],
        })

        self.assertEqual(response.status_code, 200)
        task_id = response.get_json()['task_id']
        with server.app.app_context():
            task = server.KBDuplicateCheckTask.query.get(task_id)
            task.task_id = 'test-duplicate-start'
            server.db.session.commit()
            self.assertEqual(task.question, '扫地机吐头发怎么办？')
            self.assertEqual(server._kd_json_load(task.product_names_json, []), ['G30'])

    @patch.object(server, '_sm_load_embedding_config', return_value={
        'api_url': 'https://example.test/v1/embeddings',
        'api_key': '',
        'model': 'test-embedding',
        'dimensions': 3,
    })
    def test_index_rebuild_requires_api_key(self, _config):
        client = server.app.test_client()

        response = client.post('/api/kb/duplicate-check/index/rebuild', json={
            'library': 'knowledge_base_v1',
            'mode': 'full',
        })

        self.assertEqual(response.status_code, 400)
        self.assertIn('API Key', response.get_json()['message'])

    @patch.object(server, '_kd_spawn_index_job', return_value=True)
    @patch.object(server, '_sm_load_embedding_config', return_value={
        'api_url': 'https://example.test/v1/embeddings',
        'api_key': 'test-key',
        'model': 'test-embedding',
        'dimensions': 3,
    })
    def test_index_rebuild_creates_independent_job(self, _config, _spawn):
        client = server.app.test_client()
        response = client.post('/api/kb/duplicate-check/index/rebuild', json={
            'library': 'knowledge_base_v1',
            'mode': 'full',
        })

        self.assertEqual(response.status_code, 200)
        job_id = response.get_json()['job_id']
        with server.app.app_context():
            job = server.KBDuplicateIndexJob.query.get(job_id)
            job.job_id = 'test-index-created'
            server.db.session.commit()
            self.assertEqual(job.mode, 'full')
            self.assertEqual(job.status, 'running')

    @patch.object(server, '_kd_sync_index', return_value={
        'embedding_error': '',
        'total': 6003,
        'done': 6003,
        'cache_hits': 120,
        'failed_count': 0,
        'updated_count': 6003,
        'cancelled': False,
    })
    def test_index_worker_persists_completion(self, _sync):
        with server.app.app_context():
            server.db.session.add(server.KBDuplicateIndexJob(
                job_id='test-index-worker',
                username='',
                library='knowledge_base_v1',
                mode='full',
                status='running',
            ))
            server.db.session.commit()
            server._kd_run_index_job('test-index-worker')
            job = server.KBDuplicateIndexJob.query.get('test-index-worker')

        self.assertEqual(job.status, 'done')
        self.assertEqual(job.done, 6003)
        self.assertEqual(job.cache_hits, 120)

    def test_completion_requires_proof_of_the_bound_save(self):
        with server.app.app_context():
            self._create_task('proof-required')
            task = server.db.session.get(server.KBDuplicateCheckTask, 'test-duplicate-proof-required')
            task.human_decision = 'update_existing'
            task.selected_source_ids_json = '["KB-001"]'
            task.status = 'pending_action'
            server.db.session.commit()
            client = SimpleNamespace(select_all=lambda *args, **kwargs: [{'question_wiki_id': 'KB-OTHER'}])
            with patch.object(server, 'get_supabase_client', return_value=client):
                response = server.app.test_client().post('/api/kb/duplicate-check/complete-after-save', json={
                    'task_id': task.task_id, 'question_wiki_id': 'KB-OTHER',
                })
            self.assertEqual(response.status_code, 409)
            self.assertEqual(server.db.session.get(server.KBDuplicateCheckTask, task.task_id).status, 'pending_action')


if __name__ == '__main__':
    unittest.main()
