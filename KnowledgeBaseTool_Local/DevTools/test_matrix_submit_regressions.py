import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch


_TEMP_DIR = None
if not os.environ.get("KMATRIX_SQLITE_PATH"):
    _TEMP_DIR = tempfile.TemporaryDirectory()
    os.environ["KMATRIX_SQLITE_PATH"] = os.path.join(_TEMP_DIR.name, "matrix-submit-regressions.db")

import server  # noqa: E402


class MatrixSubmitRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.app.config.update(TESTING=True)
        server.init_db()

    @classmethod
    def tearDownClass(cls):
        with server.app.app_context():
            server.db.session.remove()

    def setUp(self):
        catalog = patch.object(server, "parse_product_catalog", return_value={
            "扫地机": ["P20", "P30 Pro", "G30S Ultra", "P30-CANDIDATE-SOURCE"],
            "洗地机": ["A30 Pro Ultra", "A30 Pro Ultra 3.0"]})
        catalog.start()
        self.addCleanup(catalog.stop)
        intents = patch.object(server, "parse_product_release_intents", return_value={})
        intents.start()
        self.addCleanup(intents.stop)
        states = patch.object(server._NEW_PRODUCT_RELEASE_SERVICE.repository, "model_state_map", return_value={})
        states.start()
        self.addCleanup(states.stop)
        with server.app.app_context():
            server.Button.query.delete()
            server.MatrixSubmitOperation.query.delete()
            server.MatrixCloneReviewItem.query.delete()
            server.MatrixCloneDifferenceRule.query.delete()
            server.MatrixCloneReviewBatch.query.delete()
            server.ProductMatrix.query.delete()
            server.MatrixColumn.query.delete()
            server.db.session.add_all([
                server.MatrixColumn(product_name="P30 Pro", sort_order=1),
                server.MatrixColumn(product_name="G30S Ultra", sort_order=2),
                server.ProductMatrix(
                    question_wiki_id="KB-1",
                    product_name="P30 Pro",
                    is_configured=True,
                    manual_edit=True,
                    edit_source="submitted",
                    question_content="测试问题",
                    answer_content="测试答案",
                ),
                server.ProductMatrix(
                    question_wiki_id="KB-1",
                    product_name="G30S Ultra",
                    is_configured=True,
                    manual_edit=True,
                    edit_source="bulk",
                    question_content="测试问题",
                    answer_content="测试答案",
                ),
            ])
            server.db.session.commit()

        self.client = server.app.test_client()
        login = self.client.post("/login", json={"username": "admin", "password": "123456"})
        self.assertEqual(login.status_code, 200)

    def test_snapshot_uses_complete_matrix_state_when_remote_base_is_stale(self):
        changes = [{
            "question_wiki_id": "KB-1",
            "product_name": "G30S Ultra",
            "old_is_configured": False,
            "new_is_configured": True,
            "edit_source": "bulk",
        }]
        base_map = {
            "KB-1": {
                "question_wiki_id": "KB-1",
                "question": "测试问题",
                "answer": "测试答案",
                "product_name": "P20 Ultra",
            }
        }

        with server.app.app_context():
            snapshot = server._build_matrix_submit_snapshot_map(changes, base_map)["KB-1"]

        before_products = set(server._split_product_names(snapshot["before"]["products"]))
        after_products = set(server._split_product_names(snapshot["after"]["products"]))
        self.assertIn("P30 Pro", before_products)
        self.assertNotIn("G30S Ultra", before_products)
        self.assertIn("P30 Pro", after_products)
        self.assertIn("G30S Ultra", after_products)

    def test_successful_submit_leaves_manual_difference_but_clears_pending_state(self):
        payload = {
            "operation_id": "submit-regression-1",
            "attempt": 1,
            "changes": [{
                "question_wiki_id": "KB-1",
                "product_name": "G30S Ultra",
                "old_is_configured": False,
                "new_is_configured": True,
                "edit_source": "bulk",
            }],
        }

        with patch.object(server, "_maybe_pull_matrix_and_logs_from_supabase", return_value=None), patch.object(
            server, "is_supabase_button_sync_enabled", return_value=False
        ), patch.object(server, "is_supabase_matrix_enabled", return_value=False), patch.object(
            server, "get_supabase_client", return_value=None
        ), patch.object(
            server, "_fetch_kb_products_map", return_value=({"KB-1": {"P30 Pro"}}, True)
        ):
            submitted = self.client.post("/api/matrix/submit_changes", json=payload)
            mismatch = self.client.post("/api/matrix/mismatch_changes", json={"wiki_ids": ["KB-1"]})

        self.assertEqual(submitted.status_code, 200, submitted.get_data(as_text=True))
        self.assertEqual(mismatch.status_code, 200, mismatch.get_data(as_text=True))
        self.assertEqual(mismatch.get_json()["count"], 0)

        with server.app.app_context():
            row = server.ProductMatrix.query.filter_by(
                question_wiki_id="KB-1", product_name="G30S Ultra"
            ).one()
            self.assertTrue(row.manual_edit)
            self.assertEqual(row.edit_source, "submitted")

    def test_editing_a_submitted_cell_makes_it_pending_again(self):
        with patch.object(server, "_maybe_pull_matrix_and_logs_from_supabase", return_value=None), patch.object(
            server, "is_supabase_matrix_enabled", return_value=False
        ), patch.object(
            server, "_fetch_kb_products_map", return_value=({"KB-1": {"P30 Pro"}}, True)
        ):
            updated = self.client.post("/api/matrix/update", json={
                "question_wiki_id": "KB-1",
                "product_name": "G30S Ultra",
                "is_configured": True,
            })
            mismatch = self.client.post("/api/matrix/mismatch_changes", json={"wiki_ids": ["KB-1"]})

        self.assertEqual(updated.status_code, 200, updated.get_data(as_text=True))
        self.assertEqual(mismatch.status_code, 200, mismatch.get_data(as_text=True))
        self.assertEqual(mismatch.get_json()["count"], 1)
        self.assertEqual(mismatch.get_json()["changes"][0]["edit_source"], "cell")

    def test_cell_edit_does_not_write_authoritative_matrix_before_submit(self):
        with patch.object(server, "_maybe_pull_matrix_and_logs_from_supabase", return_value=None), patch.object(
            server, "is_supabase_matrix_enabled", return_value=True
        ), patch.object(server, "get_supabase_client") as get_client:
            updated = self.client.post("/api/matrix/update", json={
                "question_wiki_id": "KB-1",
                "product_name": "G30S Ultra",
                "is_configured": False,
            })

        self.assertEqual(updated.status_code, 200, updated.get_data(as_text=True))
        get_client.assert_not_called()

    def test_batch_edit_does_not_write_authoritative_matrix_before_submit(self):
        with patch.object(server, "_maybe_pull_matrix_and_logs_from_supabase", return_value=None), patch.object(
            server, "is_supabase_matrix_enabled", return_value=True
        ), patch.object(server, "get_supabase_client") as get_client:
            updated = self.client.post("/api/matrix/batch_update", json={
                "question_wiki_ids": ["KB-1"],
                "product_name": "G30S Ultra",
                "is_configured": False,
            })

        self.assertEqual(updated.status_code, 200, updated.get_data(as_text=True))
        get_client.assert_not_called()

    def test_blocked_clone_review_does_not_call_unified_writer(self):
        payload = {
            "operation_id": "blocked-before-unified-write",
            "changes": [{
                "question_wiki_id": "KB-1",
                "product_name": "G30S Ultra",
                "old_is_configured": False,
                "new_is_configured": True,
                "edit_source": "bulk",
            }],
        }

        with patch.object(server, "_active_clone_review_batches_for_changes", return_value=[
            SimpleNamespace(batch_id="blocked-batch")
        ]), patch.object(server, "is_supabase_matrix_enabled", return_value=True), patch.object(
            server, "get_supabase_client", side_effect=AssertionError("unified writer must not run")
        ):
            response = self.client.post("/api/matrix/submit_changes", json=payload)

        self.assertEqual(response.status_code, 409, response.get_data(as_text=True))
        self.assertEqual(response.get_json()["code"], "clone_review_required")

    def test_submit_column_sync_registers_local_models_before_unified_writer(self):
        remote_client = MagicMock()
        remote_client.upsert.return_value = SimpleNamespace(status_code=200, text='')

        with server.app.app_context():
            synced = server._sync_submit_matrix_columns(remote_client, [{
                "product_name": "G30S Ultra",
            }])

        self.assertEqual(synced, 1)
        remote_client.upsert.assert_called_once_with(
            'matrix_column',
            [{'product_name': 'G30S Ultra', 'sort_order': 2}],
            on_conflict='product_name',
        )

    def test_submit_column_sync_fails_closed_when_registry_write_fails(self):
        remote_client = MagicMock()
        remote_client.upsert.return_value = SimpleNamespace(status_code=500, text='write failed')

        with server.app.app_context(), self.assertRaisesRegex(RuntimeError, '主库型号列同步失败'):
            server._sync_submit_matrix_columns(remote_client, [{
                "product_name": "G30S Ultra",
            }])

    def test_pending_failure_preserves_remote_formal_item(self):
        remote_client = MagicMock()
        remote_client.rpc.return_value = SimpleNamespace(
            status_code=200, text='', json=lambda: {'success': True},
        )
        payload = {
            'operation_id': 'mixed-submit-compensation',
            'changes': [
                {
                    'question_wiki_id': 'KB-1', 'product_name': 'G30S Ultra',
                    'old_is_configured': True, 'new_is_configured': False,
                    'edit_source': 'cell',
                },
                {
                    'question_wiki_id': 'KB-1', 'product_name': 'P30 Pro',
                    'old_is_configured': True, 'new_is_configured': False,
                    'edit_source': 'cell',
                },
            ],
        }

        with server.app.app_context():
            server.ProductMatrix.query.filter_by(question_wiki_id='KB-1').update({'is_configured': False})
            server.db.session.commit()

        with patch.object(server, '_maybe_pull_matrix_and_logs_from_supabase', return_value=None), patch.object(
            server, '_catalog_release_rows', return_value=[
                {'model_id': 'G30S Ultra', 'release_status': 'released'},
                {'model_id': 'P30 Pro', 'release_status': 'pending_release'},
            ]
        ), patch.object(server, 'is_supabase_matrix_enabled', return_value=True), patch.object(
            server, 'get_supabase_client', return_value=remote_client
        ), patch.object(server, '_sync_submit_matrix_columns', return_value=2), patch.object(
            server._NEW_PRODUCT_RELEASE_SERVICE, 'record_matrix_changes', side_effect=RuntimeError('pending write failed')
        ):
            response = self.client.post('/api/matrix/submit_changes', json=payload)

        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        self.assertEqual(remote_client.rpc.call_count, 1)
        results = response.get_json()['item_results']
        self.assertTrue(any(item['phase'] == 'formal_write' and item['success'] for item in results))
        self.assertTrue(any(item['phase'] == 'pending_write' and not item['success'] for item in results))
        with server.app.app_context():
            self.assertEqual(server.Button.query.filter_by(operation_id=payload['operation_id']).count(), 1)

    def test_partial_submit_retry_reuses_pending_item_and_does_not_duplicate_buttons(self):
        remote_client = MagicMock()
        remote_client.rpc.return_value = SimpleNamespace(status_code=200, text='', json=lambda: {'success': True})
        payload = {'operation_id': 'partial-retry', 'changes': [
            {'question_wiki_id': 'KB-1', 'product_name': model, 'old_is_configured': True,
             'new_is_configured': False, 'edit_source': 'cell'}
            for model in ['G30S Ultra', 'P30 Pro']
        ]}
        with server.app.app_context():
            server.ProductMatrix.query.filter_by(question_wiki_id='KB-1').update({'is_configured': False})
            server.db.session.commit()
        with patch.object(server, '_maybe_pull_matrix_and_logs_from_supabase', return_value=None), patch.object(
            server, '_catalog_release_rows', return_value=[
                {'model_id': 'G30S Ultra', 'release_status': 'released'},
                {'model_id': 'P30 Pro', 'release_status': 'pending_release'}]
        ), patch.object(server, 'is_supabase_matrix_enabled', return_value=True), patch.object(
            server, 'get_supabase_client', return_value=remote_client
        ), patch.object(server, '_sync_submit_matrix_columns', return_value=2), patch.object(
            server._NEW_PRODUCT_RELEASE_SERVICE, 'record_matrix_changes',
            side_effect=[{'ok': False, 'message': 'pending failed'}, {'ok': True, 'records': [{}]}]
        ) as pending_write:
            first = self.client.post('/api/matrix/submit_changes', json=payload)
            retried = self.client.post('/api/matrix/submit_changes', json=payload)
            repeated = self.client.post('/api/matrix/submit_changes', json=payload)
        self.assertEqual(first.status_code, 200, first.get_json())
        self.assertTrue(first.get_json()['partial_success'])
        self.assertEqual(retried.status_code, 200, retried.get_json())
        self.assertFalse(retried.get_json()['partial_success'])
        self.assertTrue(repeated.get_json()['idempotent'])
        self.assertEqual(pending_write.call_args_list[0].kwargs['operation_id'], pending_write.call_args_list[1].kwargs['operation_id'])
        with server.app.app_context():
            self.assertEqual(server.Button.query.filter_by(operation_id=payload['operation_id']).count(), 2)

    def test_unified_rpc_retries_uncertain_response_with_same_operation_id(self):
        remote_client = MagicMock()
        remote_client.rpc.side_effect = [
            TimeoutError('response timed out'),
            SimpleNamespace(status_code=200, text='', json=lambda: {'success': True, 'idempotent': True}),
        ]
        change = {
            'question_wiki_id': 'KB-1',
            'product_name': 'G30S Ultra',
            'old_is_configured': False,
            'new_is_configured': True,
        }

        result = server._submit_unified_matrix_rpc(
            remote_client, 'stable-operation-item', 'admin', 'product_matrix', change
        )

        self.assertTrue(result['success'])
        self.assertFalse(result['outcome_unknown'])
        self.assertEqual(remote_client.rpc.call_count, 2)
        first_payload = remote_client.rpc.call_args_list[0].args[1]
        second_payload = remote_client.rpc.call_args_list[1].args[1]
        self.assertEqual(first_payload, second_payload)
        self.assertEqual(first_payload['p_operation_id'], 'stable-operation-item')

    def test_unified_rpc_retries_gateway_timeout_and_rate_limit(self):
        remote_client = MagicMock()
        remote_client.rpc.side_effect = [
            SimpleNamespace(status_code=408, text='gateway timeout', json=lambda: {}),
            SimpleNamespace(status_code=429, text='upstream timeout', json=lambda: {}),
        ]

        result = server._submit_unified_matrix_rpc(
            remote_client, 'gateway-timeout-operation', 'admin', 'product_matrix', {
                'question_wiki_id': 'KB-1',
                'product_name': 'G30S Ultra',
                'old_is_configured': False,
                'new_is_configured': True,
            }
        )

        self.assertFalse(result['success'])
        self.assertTrue(result['outcome_unknown'])
        self.assertEqual(remote_client.rpc.call_count, 2)
        self.assertEqual(
            remote_client.rpc.call_args_list[0].args[1],
            remote_client.rpc.call_args_list[1].args[1],
        )

    def test_unified_rpc_returns_definitive_database_validation_error(self):
        remote_client = MagicMock()
        remote_client.rpc.return_value = SimpleNamespace(
            status_code=400,
            text='unknown model',
            json=lambda: {'code': 'P0001', 'message': 'unknown model'},
        )

        result = server._submit_unified_matrix_rpc(
            remote_client, 'definitive-validation-error', 'admin', 'product_matrix', {
                'question_wiki_id': 'KB-1',
                'product_name': 'Missing Model',
                'old_is_configured': False,
                'new_is_configured': True,
            }
        )

        self.assertFalse(result['success'])
        self.assertFalse(result['outcome_unknown'])
        self.assertEqual(remote_client.rpc.call_count, 1)

    def test_unknown_remote_outcome_stops_before_local_matrix_write(self):
        remote_client = MagicMock()
        remote_client.rpc.side_effect = TimeoutError('response timed out')
        payload = {
            'operation_id': 'remote-outcome-unknown',
            'changes': [{
                'question_wiki_id': 'KB-1',
                'product_name': 'G30S Ultra',
                'old_is_configured': False,
                'new_is_configured': True,
                'edit_source': 'cell',
            }],
        }

        with patch.object(server, '_catalog_release_rows', return_value=[
            {'model_id': 'G30S Ultra', 'release_status': 'released'},
        ]), patch.object(server, 'is_supabase_matrix_enabled', return_value=True), patch.object(
            server, 'get_supabase_client', return_value=remote_client
        ), patch.object(server, '_sync_submit_matrix_columns', return_value=1):
            response = self.client.post('/api/matrix/submit_changes', json=payload)

        self.assertEqual(response.status_code, 503, response.get_data(as_text=True))
        self.assertEqual(response.get_json()['code'], 'matrix_remote_outcome_unknown')
        self.assertEqual(remote_client.rpc.call_count, 2)
        with server.app.app_context():
            self.assertEqual(server.Button.query.filter_by(operation_id='remote-outcome-unknown').count(), 0)
            operation = server.MatrixSubmitOperation.query.filter_by(
                operation_id='remote-outcome-unknown'
            ).one()
            self.assertEqual(operation.status, 'failed')
            self.assertIn('formal_write_unknown', operation.error_message)

    def test_remote_submit_logs_include_local_failed_operation_details(self):
        remote_client = MagicMock()
        remote_client.select.return_value = SimpleNamespace(status_code=200, json=lambda: [])
        with server.app.app_context():
            server.db.session.add(server.MatrixSubmitOperation(
                operation_id='local-unknown-operation',
                status='failed',
                attempts=1,
                created_by='admin',
                error_message='{"message":"result unknown","item_results":[]}',
            ))
            server.db.session.commit()

        with patch.object(server, '_maybe_pull_matrix_and_logs_from_supabase', return_value=None), patch.object(
            server, 'is_supabase_matrix_enabled', return_value=True
        ), patch.object(server, 'get_supabase_client', return_value=remote_client):
            response = self.client.get('/api/matrix/submit_logs')

        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        local_operation = next(
            item for item in response.get_json()['data']
            if item['operation_id'] == 'local-unknown-operation'
        )
        self.assertEqual(local_operation['status'], 'failed')
        self.assertIn('result unknown', local_operation['error_message'])

    def test_local_postgresql_rpc_commits_function_writes(self):
        client = object.__new__(server.LocalPostgreSQLClient)
        client.connection = SimpleNamespace(commit=MagicMock())

        with patch.object(client, "_execute_query", return_value=[{"success": True}]), patch.object(
            server, "_assert_external_write_allowed", return_value=None
        ):
            response = client.rpc("public.submit_matrix_changes_unified", {
                "p_operation_id": "rpc-commit-regression",
                "p_actor": "admin",
                "p_source_code": "product_matrix",
                "p_changes": [],
            })

        self.assertEqual(response.status_code, 200)
        client.connection.commit.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
