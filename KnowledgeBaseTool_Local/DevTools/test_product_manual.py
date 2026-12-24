from pathlib import Path

import server


def test_product_manual_falls_back_to_code_bundle(monkeypatch):
    monkeypatch.delenv('KMATRIX_PRODUCT_MANUAL_PATH', raising=False)
    monkeypatch.setitem(server.app.config, 'LOGIN_DISABLED', True)
    monkeypatch.setattr(server, '_BASE_DIR', '/unavailable/configured/data/root')
    manual = Path(server.__file__).parent / '产品说明书.md'

    response = server.app.test_client().get('/api/product_manual')

    assert response.status_code == 200, response.get_data(as_text=True)[:150]
    assert response.mimetype == 'text/markdown'
    assert response.get_data(as_text=True) == manual.read_text(encoding='utf-8')


def test_manual_keeps_instance_and_explicit_overrides_first(monkeypatch, tmp_path):
    code = tmp_path / 'code'
    data = tmp_path / 'data'
    code.mkdir()
    data.mkdir()
    monkeypatch.setattr(server, '_CODE_DIR', str(code))
    monkeypatch.setattr(server, '_BASE_DIR', str(data))
    monkeypatch.delenv('KMATRIX_PRODUCT_MANUAL_PATH', raising=False)
    for path in (code / 'bundled_product_manual.md', data / 'product_manual.md', data / '产品说明书.md'):
        path.write_text('说明书', encoding='utf-8')
        assert Path(server._resolve_product_manual_path()) == path
    explicit = data / 'custom.md'
    explicit.write_text('自定义', encoding='utf-8')
    monkeypatch.setenv('KMATRIX_PRODUCT_MANUAL_PATH', explicit.name)
    assert Path(server._resolve_product_manual_path()) == explicit
