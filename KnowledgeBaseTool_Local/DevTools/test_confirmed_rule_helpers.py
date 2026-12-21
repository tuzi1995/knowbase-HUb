import pytest
from types import SimpleNamespace

import server


def test_recall_count_parser_accepts_blank_and_integral_decimal_values():
    assert server._quality_parse_recall_count(None, 2, '召回次数') == 0
    assert server._quality_parse_recall_count('1.0', 2, '召回次数') == 1


@pytest.mark.parametrize('value', ['1.5', '-1', 'many'])
def test_recall_count_parser_rejects_invalid_values(value):
    with pytest.raises(ValueError):
        server._quality_parse_recall_count(value, 4, '有效召回次数')


def test_month_normalization_rejects_invalid_month_numbers():
    assert server._quality_normalize_month('2026-12') == '2026-12'
    assert server._quality_normalize_month('2026-13') == ''
    assert server._quality_month_sequence('2026-12', '2026-11') == []


def test_duplicate_index_hash_ignores_keyword_and_error_lists():
    source = {
        'question': '主刷缠绕头发怎么办',
        'answer': '清理主刷',
        'similar_questions': ['滚刷有毛发'],
        'product_name': ['G30'],
        'keyword_list': ['完全不同的关键词'],
        'error_list': ['完全不同的错误'],
    }
    changed_metadata = {
        **source,
        'keyword_list': ['另一组关键词'],
        'error_list': ['另一组错误'],
    }

    assert server._kd_content_hash(source) == server._kd_content_hash(changed_metadata)


def test_scoring_lock_is_shared_and_released(monkeypatch):
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    monkeypatch.setattr(server, 'current_user', SimpleNamespace(username='isolated-tester'))
    with server.app.app_context():
        server.db.create_all()
        server.ScoringJobLock.query.delete()
        server.db.session.commit()

        assert server._scoring_claim_ids(['ICWIKI001', 'ICWIKI001']) == []
        assert server._scoring_active_lock_ids() == {'ICWIKI001'}
        assert server._scoring_claim_ids(['ICWIKI001']) == ['ICWIKI001']

        server._scoring_release_ids(['ICWIKI001'])
        assert server._scoring_active_lock_ids() == set()


def test_scoring_sample_excludes_active_ids_and_uses_requested_filtered_candidates(monkeypatch):
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)

    class FakeScoringClient:
        def select_all(self, table, filters=None, **_kwargs):
            assert table == 'kb_scores'
            assert filters['kb_id'].startswith('in.')
            return [
                {'kb_id': 'ICWIKI004', 'status': 'scoring'},
                {'kb_id': 'ICWIKI003', 'status': 'scored'},
            ]

    monkeypatch.setattr(server, 'get_supabase_client', lambda: FakeScoringClient())
    response = server.app.test_client().post('/api/scoring/sample', json={
        'count': 10,
        'ids': ['ICWIKI001', 'ICWIKI002', 'ICWIKI003', 'ICWIKI004'],
    })

    assert response.status_code == 200, response.get_json()
    assert set(response.get_json()['ids']) == {'ICWIKI001', 'ICWIKI002', 'ICWIKI003'}


def test_duplicate_check_no_add_finishes_task_but_create_action_waits_for_saved_kb():
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    with server.app.app_context():
        server.db.create_all()
        server.KBDuplicateCheckTask.query.delete()
        server.db.session.add(server.KBDuplicateCheckTask(
            task_id='task-no-add', question='q', answer='a', username='',
        ))
        server.db.session.add(server.KBDuplicateCheckTask(
            task_id='task-create', question='q2', answer='a2', username='',
        ))
        server.db.session.commit()

    client = server.app.test_client()
    no_add = client.post('/api/kb/duplicate-check/decision', json={
        'task_id': 'task-no-add', 'decision': 'no_add',
    })
    assert no_add.status_code == 200
    with server.app.app_context():
        assert server.KBDuplicateCheckTask.query.get('task-no-add').status == 'done'

    create = client.post('/api/kb/duplicate-check/decision', json={
        'task_id': 'task-create', 'decision': 'create_new',
    })
    assert create.status_code == 200
    with server.app.app_context():
        pending = server.KBDuplicateCheckTask.query.get('task-create')
        assert pending.status == 'pending_action'
        assert pending.human_decision == 'create_new'
