from unittest.mock import patch

import server


def _result(success, message=''):
    return {'success': success, 'message': message}


def test_downstream_retry_runs_only_the_requested_failed_step():
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    client = server.app.test_client()

    with patch.object(server, '_run_matrix_sync') as matrix_sync, patch.object(
        server, '_run_sync_kb_links', return_value=_result(True)
    ) as links_sync, patch.object(server, '_run_scoring_sync') as scoring_sync:
        response = client.post('/api/kb/sync_downstream', json={'retry_step': 'links'})

    assert response.status_code == 200, response.get_json()
    assert response.get_json()['retried_step'] == 'links'
    matrix_sync.assert_not_called()
    links_sync.assert_called_once_with()
    scoring_sync.assert_not_called()


def test_downstream_retry_reports_failure_without_running_later_steps():
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    client = server.app.test_client()

    with patch.object(server, '_run_matrix_sync') as matrix_sync, patch.object(
        server, '_run_sync_kb_links', return_value=_result(False, 'link API failed')
    ), patch.object(server, '_run_scoring_sync') as scoring_sync:
        response = client.post('/api/kb/sync_downstream', json={'retry_step': 'links'})

    assert response.status_code == 500
    assert response.get_json()['failed_step'] == 'links'
    assert response.get_json()['steps']['links']['message'] == 'link API failed'
    matrix_sync.assert_not_called()
    scoring_sync.assert_not_called()


def test_downstream_retry_rejects_unknown_step():
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    client = server.app.test_client()

    response = client.post('/api/kb/sync_downstream', json={'retry_step': 'governance'})

    assert response.status_code == 400


def test_scoring_database_failure_reaches_downstream_response():
    from types import SimpleNamespace
    client = SimpleNamespace(
        select_all=lambda table, **kwargs: ([{'question_wiki_id': 'KB-1', 'question': 'q', 'answer': 'a'}]
                                          if table == 'knowledge_base_v1' else []),
        upsert=lambda *args, **kwargs: SimpleNamespace(status_code=500, text='score write failed'),
    )
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    with patch.object(server, 'get_supabase_client', return_value=client), patch.object(
        server, '_supabase_has_column', return_value=True
    ):
        response = server.app.test_client().post('/api/kb/sync_downstream', json={'retry_step': 'scoring'})
    assert response.status_code == 500
    assert response.get_json()['failed_step'] == 'scoring'
    assert 'score write failed' in response.get_json()['steps']['scoring']['message']


def test_scoring_sync_preserves_scores_and_only_invalidates_changed_qa():
    from copy import deepcopy
    from types import SimpleNamespace
    scores = [
        {'id': 1, 'kb_id': 'KB-QA', 'question_content': 'q', 'answer_content': 'old',
         'product_name': 'A', 'status': 'scored', 'score_data': {'quality': 5}, 'total_score': 90, 'remarks': 'keep'},
        {'id': 2, 'kb_id': 'KB-MODEL', 'question_content': 'q', 'answer_content': 'a',
         'product_name': 'A', 'status': 'scored', 'score_data': {'quality': 4}, 'total_score': 80, 'remarks': 'keep too'},
    ]
    original = deepcopy(scores)
    written = []
    kb = [{'question_wiki_id': 'KB-QA', 'question': 'q', 'answer': 'new', 'product_name': 'A'},
          {'question_wiki_id': 'KB-MODEL', 'question': 'q', 'answer': 'a', 'product_name': 'B'}]
    client = SimpleNamespace(select_all=lambda table, **kwargs: kb if table == 'knowledge_base_v1' else scores,
                             upsert=lambda table, batch, **kwargs: written.extend(batch) or SimpleNamespace(status_code=200))
    with patch.object(server, 'get_supabase_client', return_value=client), patch.object(server, '_supabase_has_column', return_value=True):
        result = server._run_scoring_sync()
    assert result['success']
    assert [row['status'] for row in written] == ['outdated', 'scored']
    for before, after in zip(original, written):
        assert {key: after[key] for key in ('score_data', 'total_score', 'remarks')} == {
            key: before[key] for key in ('score_data', 'total_score', 'remarks')}
