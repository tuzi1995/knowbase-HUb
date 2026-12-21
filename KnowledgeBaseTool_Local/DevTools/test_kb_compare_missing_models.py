import json

import server
from DevTools.test_kb_revision_atomicity import revision_client


def test_compare_commit_saves_supplemented_models_with_content_and_audit(revision_client, monkeypatch):
    client, http = revision_client
    models = ['Z1', 'Z1 Pro', 'Z1 Mini Pure']
    monkeypatch.setattr(server, 'get_all_valid_models', lambda: (
        {model.replace(' ', '').lower(): model for model in models}, set(models),
    ))
    response = http.post('/api/kb/compare/commit', json={
        'question_wiki_id': 'KB-001',
        'answer': '合并后的售后政策',
        'product_name': 'Z1,Z1 Pro,Z1 Mini Pure',
        'expected_versions': {'KB-001': 1, 'KB-002': 1},
        'delete_ids': [],
        'operation_id': 'kb-compare-supplement-models',
        'change_source': '知识对比',
    })

    assert response.status_code == 200, response.get_json()
    primary = next(row for row in client.tables['knowledge_base_v1'] if row['question_wiki_id'] == 'KB-001')
    assert primary['product_name'] == 'Z1, Z1 Pro, Z1 Mini Pure'
    assert primary['answer'] == '合并后的售后政策'
    audits = client.tables['knowledge_base_modifications']
    assert len(audits) == 1
    assert audits[0]['change_type'] == 'edit'
    meta = json.loads(audits[0]['change_meta'])
    assert meta['after']['products'] == 'Z1, Z1 Pro, Z1 Mini Pure'
    assert meta['after']['answer'] == '合并后的售后政策'
