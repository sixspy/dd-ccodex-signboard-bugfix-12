"""BUGFIX-12 乙核：求值不得把残缺强制清单覆盖当成已强制清单假绿。

失败测（bug 现状见红）：正式区存在 effect=force_playlist 但 playlist_id 为空的覆盖时，
求值仍返回 play.kind=playlist 且 forced=True（items 空），属于空指针式假绿。
修复后口径：残缺覆盖必须显式降级并标注原因，禁止再报 forced 假绿；
合规覆盖（补号）仍正常强制清单。
"""
from __future__ import annotations

import os
import time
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


def _insert_override(conn, screen_id, effect, playlist_id=None, asset_id=None):
    cur = conn.execute(
        """
        INSERT INTO overrides(screen_id,effect,playlist_id,asset_id,note,official,active,created_at,created_by)
        VALUES(?,?,?,?,?,?,?,?,?)
        """,
        (screen_id, effect, playlist_id, asset_id, "残缺夹具", 1, 1, time.time(), "tester"),
    )
    conn.commit()
    return cur.lastrowid


def test_malformed_force_playlist_override_is_not_fake_green(client):
    """残缺强制清单覆盖不得被求值报成 forced 清单假绿。"""
    h = _login(client)
    screen, _ = _screen_and_playlist(client, h)
    with connect() as conn:
        _insert_override(conn, screen["id"], "force_playlist", playlist_id=None)

    ev = client.post(
        "/api/evaluate/screen",
        headers=h,
        json={"screen_id": screen["id"], "now_hm": "10:00", "weekday": "1"},
    )
    assert ev.status_code == 200
    body = ev.json()

    # bug 现状：play={kind: playlist, items: [], forced: True} -> 下面断言见红。
    assert not (
        isinstance(body.get("play"), dict)
        and body["play"].get("kind") == "playlist"
        and body["play"].get("forced") is True
    ), "残缺强制清单覆盖被当成已强制清单（假绿）"

    # 修复后须显式降级并可追溯原因，而不是静默回退。
    assert body.get("degraded") is True
    assert body.get("reason")
    assert "清单号" in body["reason"]
    # 降级结果不得宣称强制清单。
    assert not body.get("forced")


def test_malformed_force_asset_override_is_not_fake_green(client):
    """对称防御：force_asset 缺素材号同样不得假绿。"""
    h = _login(client)
    screen, _ = _screen_and_playlist(client, h)
    with connect() as conn:
        _insert_override(conn, screen["id"], "force_asset", asset_id=None)

    ev = client.post(
        "/api/evaluate/screen",
        headers=h,
        json={"screen_id": screen["id"], "now_hm": "10:00", "weekday": "1"},
    )
    assert ev.status_code == 200
    body = ev.json()
    assert body.get("degraded") is True
    assert not (
        isinstance(body.get("play"), dict)
        and body["play"].get("kind") == "asset"
        and body["play"].get("forced") is True
    )


def test_well_formed_force_playlist_still_forces(client):
    """补号后的合规覆盖：求值仍按强制清单正常返回（修复不得误伤正常链路）。"""
    h = _login(client)
    screen, playlist = _screen_and_playlist(client, h)
    with connect() as conn:
        _insert_override(conn, screen["id"], "force_playlist", playlist_id=playlist["id"])

    ev = client.post(
        "/api/evaluate/screen",
        headers=h,
        json={"screen_id": screen["id"], "now_hm": "10:00", "weekday": "1"},
    )
    assert ev.status_code == 200
    body = ev.json()
    assert body["source"] == "override"
    assert body["play"]["kind"] == "playlist"
    assert body["play"]["forced"] is True
    assert len(body["play"]["items"]) >= 1
    assert not body.get("degraded")
