from DevTools.test_kb_revision_atomicity import revision_client


def test_compare_delete_requires_the_displayed_version_and_logs_only_that_kb(revision_client):
    _, http = revision_client
    payload = {
        'ids': ['KB-002'], 'change_source': '知识对比',
        'expected_versions': {'KB-002': 2},
    }
    stale = http.post('/api/kb/delete', json=payload)
    assert stale.status_code == 409
    assert stale.get_json()['conflict']
    assert http.get('/api/kb/modifications?operation=delete').get_json()['data'] == []

    payload['expected_versions'] = {'KB-002': 1}
    response = http.post('/api/kb/delete', json=payload)
    assert response.get_json()['newly_marked_count'] == 1
    retry = http.post('/api/kb/delete', json=payload)
    assert retry.get_json()['newly_marked_count'] == 0
    logs = http.get('/api/kb/modifications?source_module=知识对比').get_json()['data']
    assert [(log['question_wiki_id'], log['change_type']) for log in logs] == [('KB-002', 'delete')]
    assert logs[0]['before']['question'] == '如何保养？'
    assert http.get('/api/kb/KB-001/modification-status').get_json()['pending_count'] == 0
