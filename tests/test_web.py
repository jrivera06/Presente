"""Pruebas del portal: logotipo y recursos estáticos."""


def test_logo_estatico_y_login(engine, monkeypatch):
    from fastapi.testclient import TestClient

    from presente.config import get_settings

    monkeypatch.setenv("PRESENTE_SECRET_KEY", "x" * 40)
    get_settings.cache_clear()
    from presente.web import create_app

    c = TestClient(create_app())
    for archivo in ("logo.png", "logo_texto.png", "icono.png", "favicon.png"):
        r = c.get(f"/static/{archivo}")
        assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    html = c.get("/login").text
    assert "/static/logo.png" in html and "/static/favicon.png" in html
    assert "<header>" not in html            # en el ingreso solo va el logotipo grande
    get_settings.cache_clear()
