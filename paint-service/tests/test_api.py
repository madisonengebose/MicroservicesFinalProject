import io
import json

from PIL import Image


def _jpeg(color=(200, 120, 90), size=(64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="JPEG")
    return buf.getvalue()


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_username_only_login_creates_then_reuses_account(client):
    r = client.post("/auth/login", json={"username": "Carol_Paints"})
    assert r.status_code == 201 and r.json()["new_account"]
    assert r.json()["user"]["username"] == "carol_paints"

    again = client.post("/auth/login", json={"username": "CAROL_PAINTS"})
    assert again.status_code == 200 and not again.json()["new_account"]
    assert again.json()["user"]["id"] == r.json()["user"]["id"]

    token = again.json()["access_token"]
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["username"] == "carol_paints"


def test_username_rules(client):
    for bad in ["ab", "has space", "x" * 31, "emoji🎨"]:
        assert client.post("/auth/login", json={"username": bad}).status_code == 422, bad


def test_admin_account_still_needs_its_password(client):
    assert client.post("/auth/login", json={"username": "admin"}).status_code == 401
    assert client.post("/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    r = client.post("/auth/login", json={"username": "admin", "password": "admin-password"})
    assert r.status_code == 200 and r.json()["user"]["is_admin"]


def test_protected_endpoints_need_a_token(client):
    for method, path in [("get", "/paints"), ("get", "/projects"), ("get", "/admin/stats")]:
        assert getattr(client, method)(path).status_code == 401
    bad = {"Authorization": "Bearer not-a-real-token"}
    assert client.get("/paints", headers=bad).status_code == 401


def test_paint_crud_and_duplicates(client, alice):
    r = client.post("/paints", headers=alice, json={"name": "Payne's Gray", "brand": "Liquitex",
                                                    "hex": "#536878"})
    assert r.status_code == 201
    paint_id = r.json()["id"]

    dup = client.post("/paints", headers=alice, json={"name": "payne's gray", "brand": "liquitex",
                                                      "hex": "#536878"})
    assert dup.status_code == 409

    assert client.post("/paints", headers=alice,
                       json={"name": "Bad", "hex": "blue"}).status_code == 422

    r = client.put(f"/paints/{paint_id}", headers=alice,
                   json={"name": "Payne's Gray", "brand": "Liquitex", "hex": "#4F6475"})
    assert r.json()["hex"] == "#4f6475"

    names = [p["name"] for p in client.get("/paints", headers=alice).json()]
    assert "Payne's Gray" in names

    assert client.delete(f"/paints/{paint_id}", headers=alice).status_code == 204
    assert client.delete(f"/paints/{paint_id}", headers=alice).status_code == 404


def test_users_cannot_see_each_others_paints(client, alice, bob):
    pid = client.post("/paints", headers=alice,
                      json={"name": "Alizarin Crimson", "hex": "#9e2a2b"}).json()["id"]
    assert all(p["id"] != pid for p in client.get("/paints", headers=bob).json())
    assert client.delete(f"/paints/{pid}", headers=bob).status_code == 404


def test_project_lifecycle(client, alice, bob):
    palette = [{"hex": "#f4b393", "share": 0.4,
                "chosen": {"paint_id": None, "name": "Peach Mix", "hex": "#f2b090", "delta_e": 2.1}},
               {"hex": "#b4a7d6", "share": 0.2, "no_close_match": True}]
    r = client.post("/projects", headers=alice,
                    data={"name": "Sunset", "notes": "Warm sky", "palette": json.dumps(palette)},
                    files={"image": ("sunset.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 201, r.text
    project = r.json()
    assert project["has_image"] and len(project["palette"]) == 2

    img = client.get(project["image_url"], headers=alice)
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg"
    thumb = client.get(project["image_url"] + "?size=thumb", headers=alice)
    assert thumb.status_code == 200

    pid = project["id"]
    assert client.get(f"/projects/{pid}", headers=bob).status_code == 404
    assert client.get(f"/projects/{pid}/image", headers=bob).status_code == 404
    assert client.patch(f"/projects/{pid}", headers=bob, json={"notes": "x"}).status_code == 404
    assert client.delete(f"/projects/{pid}", headers=bob).status_code == 404

    r = client.patch(f"/projects/{pid}", headers=alice, json={"notes": "Use thin glazes"})
    assert r.json()["notes"] == "Use thin glazes"

    assert client.delete(f"/projects/{pid}", headers=alice).status_code == 204
    assert client.get(f"/projects/{pid}", headers=alice).status_code == 404


def test_project_rejects_bad_uploads(client, alice):
    r = client.post("/projects", headers=alice, data={"name": "Broken"},
                    files={"image": ("x.jpg", b"not an image", "image/jpeg")})
    assert r.status_code == 400
    r = client.post("/projects", headers=alice, data={"name": "Bad palette", "palette": "[{\"hex\": 5}]"})
    assert r.status_code == 422


def test_admin_stats_requires_admin(client, alice, admin):
    assert client.get("/admin/stats", headers=alice).status_code == 403

    client.get("/paints", headers=alice)
    stats = client.get("/admin/stats", headers=admin).json()
    assert stats["service"] == "paint-service"
    by_path = {(e["method"], e["path"]): e for e in stats["endpoints"]}
    assert by_path[("GET", "/paints")]["calls"] >= 1
    assert ("GET", "/projects/{project_id}") in by_path
    assert all("/projects/1" != e["path"] for e in stats["endpoints"])


def test_admin_can_reset_stats(client, admin):
    assert client.delete("/admin/stats", headers=admin).status_code == 204
    stats = client.get("/admin/stats", headers=admin).json()
    assert stats["total_calls"] <= 2
