import io

import httpx
from PIL import Image

import app.main as main


def _png(color=(43, 58, 85)) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (80, 40), color)
    img.paste((244, 179, 147), (0, 0, 40, 40))
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_extract_is_public(client):
    r = client.post("/palette/extract", files={"image": ("a.png", _png(), "image/png")},
                    data={"k": "2"})
    assert r.status_code == 200, r.text
    hexes = {c["hex"] for c in r.json()["colors"]}
    assert hexes == {"#f4b393", "#2b3a55"}


def test_extract_rejects_non_images(client):
    r = client.post("/palette/extract", files={"image": ("a.png", b"nope", "image/png")})
    assert r.status_code == 400


def test_match_requires_sign_in(client):
    body = {"colors": ["#2b3a55"], "paints": [{"name": "Navy", "hex": "#2a3a56"}]}
    assert client.post("/palette/match", json=body).status_code == 401
    bad = {"Authorization": "Bearer forged.token.value"}
    assert client.post("/palette/match", json=body, headers=bad).status_code == 401


def test_match_with_explicit_paints(client, user_headers):
    body = {"colors": ["#2b3a55"], "top_k": 1,
            "paints": [{"name": "Navy", "hex": "#2a3a56"}, {"name": "Lemon", "hex": "#fff44f"}]}
    r = client.post("/palette/match", json=body, headers=user_headers)
    assert r.status_code == 200
    assert r.json()["matches"][0]["best"]["name"] == "Navy"


def test_analyze_calls_paint_service_with_users_token(client, user_headers, monkeypatch):
    seen = {}

    def handler(request: httpx.Request):
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=[{"id": 7, "name": "Peach", "brand": "", "hex": "#f4b090"}])

    monkeypatch.setattr(main, "_http", httpx.AsyncClient(
        base_url="http://paint-service", transport=httpx.MockTransport(handler)))
    r = client.post("/palette/analyze", headers=user_headers,
                    files={"image": ("a.png", _png(), "image/png")}, data={"k": "2"})
    assert r.status_code == 200, r.text
    assert seen["auth"] == user_headers["Authorization"]
    colors = r.json()["colors"]
    peach = next(c for c in colors if c["hex"] == "#f4b393")
    assert peach["best"]["paint_id"] == 7 and not peach["no_close_match"]


def test_admin_stats(client, user_headers, admin_headers):
    assert client.get("/palette/admin/stats", headers=user_headers).status_code == 403
    stats = client.get("/palette/admin/stats", headers=admin_headers).json()
    paths = {e["path"] for e in stats["endpoints"]}
    assert "/palette/extract" in paths and "/palette/match" in paths


def test_swatch_endpoint(client):
    buf = io.BytesIO()
    Image.new("RGB", (100, 100), (222, 23, 72)).save(buf, format="PNG")
    r = client.post("/palette/swatch", files={"image": ("s.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200 and r.json()["hex"] == "#de1748"
