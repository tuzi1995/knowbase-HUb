"""Offline user identity binding through real authenticated HTTP routes."""
import pytest
from werkzeug.security import generate_password_hash
import server


@pytest.fixture
def release_actor(monkeypatch):
    monkeypatch.setitem(server.app.config, 'TESTING', True)
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', False)
    monkeypatch.setitem(server.app.config, 'MULTI_ACCOUNT_ENABLED', False)
    monkeypatch.setattr(server, '_kd_validate_save_context', lambda *args: None)
    with server.app.app_context():
        server.db.create_all()
        user = server.User.query.filter_by(username='release-operator').first()
        if user is None:
            user = server.User(username='release-operator')
            server.db.session.add(user)
        user.password_hash = generate_password_hash('operator-password')
        server.db.session.commit()
    client = server.app.test_client()
    assert client.post('/login', json=dict(username='release-operator', password='operator-password')).status_code == 200
    return client


@pytest.mark.parametrize('path,method', [
    ('/api/new-product-release/models/M1/publish', 'publish'),
    ('/api/models/M1/release', 'publish'),
    ('/api/new-product-release/models/M1/cancel', 'cancel'),
    ('/api/new-product-release/models/M1/reapply', 'reapply'),
    ('/api/kb/K1/changes', 'save_change'),
    ('/api/kb/K1/pending-changes', 'save_change'),
    ('/api/pending-changes/P1/replace', 'replace_pending'),
    ('/api/pending-changes/P1/cancel', 'cancel_pending'),
])
def test_identity_fields_always_come_from_session(release_actor, monkeypatch, path, method):
    captured = []
    def operation(*args, **kwargs):
        payload = kwargs.get('payload') or next(arg for arg in reversed(args) if isinstance(arg, dict))
        captured.append(payload)
        return {'ok': True}
    monkeypatch.setattr(server._NEW_PRODUCT_RELEASE_SERVICE, method, operation)
    response = release_actor.post(path, json=dict(actor='other-user', requested_by='other-user',
        confirmed_by='other-user', request_id='R1', snapshot={'answer': 'safe content'}))
    assert response.status_code == 200, response.json
    assert len(captured) == 1
    assert {captured[0][key] for key in ('actor', 'requested_by', 'confirmed_by')} == {'release-operator'}


@pytest.mark.parametrize('payload', [[], 'invalid', 7])
def test_invalid_release_payload_returns_400_without_service_call(release_actor, monkeypatch, payload):
    def operation(*args, **kwargs):
        pytest.fail('Invalid body must not reach the business service')
    monkeypatch.setattr(server._NEW_PRODUCT_RELEASE_SERVICE, 'publish', operation)
    assert release_actor.post('/api/new-product-release/models/M1/publish', json=payload).status_code == 400
