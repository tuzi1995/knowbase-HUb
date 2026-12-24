import sys
from types import SimpleNamespace

import pytest
import production_server
from runtime_safety import configured_secret


def test_wsgi_entry_requires_production(monkeypatch):
    monkeypatch.delenv('KMATRIX_PRODUCTION', raising=False)
    with pytest.raises(RuntimeError, match='production configuration'):
        production_server.main()


def test_wsgi_entry_uses_configured_host_and_initialization(monkeypatch):
    calls = []
    monkeypatch.setenv('KMATRIX_PRODUCTION', '1')
    monkeypatch.setenv('KMATRIX_BACKEND_HOST', '0.0.0.0')
    monkeypatch.setenv('KMATRIX_BACKEND_PORT', '8085')
    app = object()
    monkeypatch.setitem(sys.modules, 'server', SimpleNamespace(app=app,
        init_db=lambda: calls.append('validate'),
        _start_supabase_outbox_background_worker=lambda: calls.append('worker')))
    monkeypatch.setitem(sys.modules, 'waitress', SimpleNamespace(
        serve=lambda received, **kw: calls.append((received, kw))))
    production_server.main()
    assert calls == ['validate', 'worker', (app, {'listen': '0.0.0.0:5173 0.0.0.0:8085', 'threads': 8})]


def test_service_secret_file_rotation_and_failure(monkeypatch, tmp_path):
    monkeypatch.setenv('SYNTHETIC_SERVICE_TOKEN', 'old-inline')
    path = tmp_path / 'token'
    path.write_text('synthetic-first\n')
    monkeypatch.setenv('SYNTHETIC_SERVICE_TOKEN_FILE', str(path))
    assert configured_secret('SYNTHETIC_SERVICE_TOKEN') == 'synthetic-first'
    path.write_text('synthetic-second\n')
    assert configured_secret('SYNTHETIC_SERVICE_TOKEN') == 'synthetic-second'
    for value in ['', '   ']:
        path.write_text(value)
        with pytest.raises(RuntimeError, match='secret file'):
            configured_secret('SYNTHETIC_SERVICE_TOKEN')
    path.unlink()
    with pytest.raises(RuntimeError, match='secret file'):
        configured_secret('SYNTHETIC_SERVICE_TOKEN')
