"""BUGFIX-12 甲核：强制清单覆盖缺清单号，正式区必须零增拒写。

夹具复现「force_playlist 无清单号仍成功」：
- 失败测：缺清单号的正式覆盖被建成（200）且正式 overrides 增行（bug 现状，见红）。
- 修复后口径（甲路径）：缺清单号 -> 400 拒写，正式 overrides 零增、既有激活行不被静默停用；
  补号后同口才允许生效；残缺载荷只许落影子草案，不得混入正式。
鉴权不在本修范围。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

from db import connect, init_db  # noqa: E402
from app import app  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_db(tmp_path, monkeypatch):
    db = tmp_path / "app.db"
    monkeypatch.setattr("db.DB_PATH", db)
    monkeypatch.setattr("db.DATA", tmp_path)
    if db.exists():
        db.unlink()
    init_db()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _login(client, username="writer", password="writer123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _screen_and_playlist(client, h):
    screens = client.get("/api/screens", headers=h).json()["items"]
    screen = next(s for s in screens if s["code"] == "scr_lobby_main")
    playlists = client.get("/api/playlists", headers=h).json()["items"]
    playlist = next(p for p in playlists if p["code"] == "pl_lobby_day")
    return screen, playlist


def _official_rows(conn, screen_id):
    return conn.execute(
        "SELECT * FROM overrides WHERE screen_id=? AND official=1",
        (screen_id,),
    ).fetchall()


def _active_row(conn, screen_id):
    return conn.execute(
        "SELECT * FROM overrides WHERE screen_id=? AND official=1 AND active=1 ORDER BY id DESC LIMIT 1",
        (screen_id,),
    ).fetchone()


def test_force_playlist_without_playlist_id_is_rejected_zero_growth(client):
    """夹具复现：缺清单号的 force_playlist 正式覆盖仍被建成（应拒写且正式零增）。"""
    h = _login(client)
    screen, _ = _screen_and_playlist(client, h)

    with connect() as conn:
        before = len(_official_rows(conn, screen["id"]))

    r = client.post(
        "/api/overrides/official",
        headers=h,
        json={"screen_id": screen["id"], "effect": "force_playlist", "playlist_id": None},
    )

    with connect() as conn:
        after_rows = _official_rows(conn, screen["id"])
        after = len(after_rows)

    # 甲路径：必须 400 拒写。bug 现状返回 200 -> 断言失败见红。
    assert r.status_code == 400, r.text
    # 正式区零增：不得写入残缺覆盖。
    assert after == before
    # 残缺载荷不得带 forced 成功态。
    assert not any(row["effect"] == "force_playlist" and not row["playlist_id"] for row in after_rows)


def test_rejected_override_keeps_existing_active_row(client):
    """缺清单号拒写时，同屏既有正式激活覆盖必须原样生效，不得被静默停用。"""
    h = _login(client)
    screen, playlist = _screen_and_playlist(client, h)

    ok = client.post(
        "/api/overrides/official",
        headers=h,
        json={"screen_id": screen["id"], "effect": "force_playlist", "playlist_id": playlist["id"]},
    )
    assert ok.status_code == 200, ok.text
    with connect() as conn:
        kept_id = _active_row(conn, screen["id"])["id"]

    bad = client.post(
        "/api/overrides/official",
        headers=h,
        json={"screen_id": screen["id"], "effect": "force_playlist", "playlist_id": None},
    )
    assert bad.status_code == 400, bad.text

    with connect() as conn:
        rows = _official_rows(conn, screen["id"])
        active = _active_row(conn, screen["id"])
    # 没有新增行，原激活行仍在且仍激活。
    assert [row["id"] for row in rows] == [kept_id]
    assert active is not None and active["id"] == kept_id and active["active"] == 1


def test_supplement_playlist_id_takes_effect(client):
    """补号后才生效：同口携带存在的清单号，正式覆盖可建成且激活。"""
    h = _login(client)
    screen, playlist = _screen_and_playlist(client, h)

    r = client.post(
        "/api/overrides/official",
        headers=h,
        json={"screen_id": screen["id"], "effect": "force_playlist", "playlist_id": playlist["id"]},
    )
    assert r.status_code == 200, r.text
    oid = r.json()["id"]

    with connect() as conn:
        row = conn.execute("SELECT * FROM overrides WHERE id=?", (oid,)).fetchone()
    assert row["official"] == 1 and row["active"] == 1
    assert row["effect"] == "force_playlist" and row["playlist_id"] == playlist["id"]

    ev = client.post(
        "/api/evaluate/screen",
        headers=h,
        json={"screen_id": screen["id"], "now_hm": "10:00", "weekday": "1"},
    )
    assert ev.status_code == 200
    body = ev.json()
    assert body["source"] == "override"
    assert body["play"]["kind"] == "playlist" and body["play"]["forced"] is True


def test_missing_playlist_id_only_allowed_as_shadow_draft(client):
    """乙路径语义（与甲不混用）：残缺载荷只许落影子草案，正式区零改。"""
    h = _login(client)
    screen, _ = _screen_and_playlist(client, h)

    with connect() as conn:
        official_before = len(_official_rows(conn, screen["id"]))

    r = client.post(
        "/api/overrides/shadow",
        headers=h,
        json={"screen_id": screen["id"], "effect": "force_playlist", "playlist_id": None},
    )
    # 影子口同样受 effect 载荷联检：残缺不得写入任何覆盖（含影子）。
    assert r.status_code == 400, r.text

    with connect() as conn:
        official_after = len(_official_rows(conn, screen["id"]))
        shadow_cnt = conn.execute(
            "SELECT COUNT(*) c FROM override_shadows WHERE screen_id=? AND effect='force_playlist'",
            (screen["id"],),
        ).fetchone()["c"]
    assert official_after == official_before
    assert shadow_cnt == 0


def test_force_asset_requires_asset_id_by_same_joint_check(client):
    """联检对称性：force_asset 缺素材号同属残缺载荷，正式零增拒写。"""
    h = _login(client)
    screen, _ = _screen_and_playlist(client, h)

    with connect() as conn:
        before = len(_official_rows(conn, screen["id"]))

    r = client.post(
        "/api/overrides/official",
        headers=h,
        json={"screen_id": screen["id"], "effect": "force_asset", "asset_id": None},
    )
    assert r.status_code == 400, r.text
    with connect() as conn:
        assert len(_official_rows(conn, screen["id"])) == before
