from io import BytesIO

import server


class FakeResponse:
    def __init__(self, status_code, text):
        self.status_code = status_code
        self.text = text


class FakeRecallClient:
    def __init__(self, rows):
        self.rows = [dict(row) for row in rows]
        self.fail_next_upsert_after_write = False

    def select_all(self, table, filters=None, **_kwargs):
        assert table == 'kb_recall'
        month_filter = (filters or {}).get('month', '')
        month = month_filter.removeprefix('eq.')
        return [dict(row) for row in self.rows if row.get('month') == month]

    def delete(self, table, filters):
        assert table == 'kb_recall'
        month = filters['month'].removeprefix('eq.')
        self.rows = [row for row in self.rows if row.get('month') != month]
        return FakeResponse(200, 'deleted')

    def upsert(self, table, rows, on_conflict=None):
        assert table == 'kb_recall'
        assert on_conflict == 'kb_id,month'
        for row in rows:
            key = (row['kb_id'], row['month'])
            self.rows = [item for item in self.rows if (item['kb_id'], item['month']) != key]
            self.rows.append(dict(row))
        if self.fail_next_upsert_after_write:
            self.fail_next_upsert_after_write = False
            return FakeResponse(500, 'injected failure after write')
        return FakeResponse(200, 'upserted')


def _post_csv(client, content, month='2026-11'):
    return client.post(
        '/api/governance/import',
        data={
            'month': month,
            'file': (BytesIO(content.encode('utf-8')), 'recall.csv'),
        },
        content_type='multipart/form-data',
    )


def _prepare_isolated_app():
    server.app.config.update(TESTING=True, LOGIN_DISABLED=True)
    with server.app.app_context():
        server.db.create_all()
        server.KBRecall.query.delete()
        server.db.session.commit()


def test_governance_import_accepts_integer_decimal_and_rejects_bad_rows(monkeypatch):
    _prepare_isolated_app()
    monkeypatch.setattr(server, 'get_supabase_client', lambda: None)
    client = server.app.test_client()

    valid = _post_csv(
        client,
        'question_wiki_id,recall_count,valid_recall_count\nICWIKI001,1.0,1\nICWIKI002,,\n',
    )
    assert valid.status_code == 200, valid.get_json()
    assert valid.get_json()['count'] == 2

    invalid = _post_csv(
        client,
        'question_wiki_id,recall_count,valid_recall_count\nICWIKI003,1.5,1\n',
    )
    assert invalid.status_code == 400
    with server.app.app_context():
        rows = server.KBRecall.query.order_by(server.KBRecall.kb_id).all()
        assert [(row.kb_id, row.recall_count, row.valid_recall_count) for row in rows] == [
            ('ICWIKI001', 1, 1),
            ('ICWIKI002', 0, 0),
        ]


def test_governance_remote_import_failure_restores_remote_and_local_month(monkeypatch):
    _prepare_isolated_app()
    prior = {
        'kb_id': 'ICWIKI001',
        'month': '2026-11',
        'recall_count': 9,
        'valid_recall_count': 4,
    }
    fake = FakeRecallClient([prior])
    fake.fail_next_upsert_after_write = True
    monkeypatch.setattr(server, 'get_supabase_client', lambda: fake)
    client = server.app.test_client()

    response = _post_csv(
        client,
        'question_wiki_id,recall_count,valid_recall_count\nICWIKI002,3,2\n',
    )

    assert response.status_code == 502, response.get_json()
    assert response.get_json()['local_restored'] is True
    assert response.get_json()['remote_restored'] is True
    assert fake.rows == [prior]
    with server.app.app_context():
        assert server.KBRecall.query.filter_by(month='2026-11').count() == 0


def test_governance_query_rejects_reversed_month_range(monkeypatch):
    _prepare_isolated_app()
    monkeypatch.setattr(server, 'get_supabase_client', lambda: None)
    response = server.app.test_client().get(
        '/api/governance/data?month=2026-12&end_month=2026-11'
    )
    assert response.status_code == 400
    assert '不能早于' in response.get_json()['message']
