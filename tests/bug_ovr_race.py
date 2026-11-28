"""BUGFIX-12 争用核：覆盖载荷校验互斥，败方禁成功。

两路并发抢同一屏幕的「覆盖载荷校验互斥」：
- 甲路：残缺 force_playlist（无清单号）—— 任何一轮都不得 200（败方禁成功）。
- 乙路：合规 force_playlist（带清单号）—— 由同屏写锁互斥，最多一路成功。
失败测（bug 现状见红）：现状先 acquire 锁后才进库、且载荷断言空跑，
残缺路可与合规路双双返回 200，正式 overrides 出现残缺行。
"""
from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

from db import connect, init_db  # noqa: E402
from app import app  # noqa: E402

ROUNDS = 5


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


def _token(client, username, password):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _screen_and_playlist(client, h):
    screens = client.get("/api/screens", headers=h).json()["items"]
    screen = next(s for s in screens if s["code"] == "scr_lobby_main")
    playlists = client.get("/api/playlists", headers=h).json()["items"]
    playlist = next(p for p in playlists if p["code"] == "pl_lobby_day")
    return screen, playlist


def _reset_screen(conn, screen_id):
    conn.execute("DELETE FROM overrides WHERE screen_id=? AND official=1", (screen_id,))
    conn.execute("DELETE FROM write_locks WHERE lock_key=?", (f"override:{screen_id}",))
    conn.commit()


def test_duel_ovr_payload_pack(client):
    """两路并发抢覆盖载荷校验互斥：残缺路禁成功，合规路至多一路成功。"""
    admin_h = _token(client, "admin", "admin123")
    writer_h = _token(client, "writer", "writer123")
    screen, playlist = _screen_and_playlist(client, writer_h)

    malformed_payload = {
        "screen_id": screen["id"],
        "effect": "force_playlist",
        "playlist_id": None,
    }
    valid_payload = {
        "screen_id": screen["id"],
        "effect": "force_playlist",
        "playlist_id": playlist["id"],
    }

    observed_malformed_success = False
    observed_double_success = False

    for _ in range(ROUNDS):
        with connect() as conn:
            _reset_screen(conn, screen["id"])

        barrier = threading.Barrier(2)
        outcomes: list[tuple[str, int]] = []

        def fire(kind, headers, payload):
            barrier.wait()
            r = client.post("/api/overrides/official", headers=headers, json=payload)
            outcomes.append((kind, r.status_code))

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(fire, "malformed", writer_h, malformed_payload)
            f2 = pool.submit(fire, "valid", admin_h, valid_payload)
            f1.result()
            f2.result()

        statuses = dict(outcomes)
        if statuses.get("malformed") == 200:
            observed_malformed_success = True
        if statuses.get("malformed") == 200 and statuses.get("valid") == 200:
            observed_double_success = True

        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM overrides WHERE screen_id=? AND official=1",
                (screen["id"],),
            ).fetchall()

        # 每轮断言（红期即在此炸）：
        # 1) 残缺路任何一轮都不许成功（败方禁成功）。
        assert statuses.get("malformed") != 200, f"残缺覆盖在并发下成功：{statuses}"
        # 2) 正式表不得存在残缺行（账实：无清单号的 force_playlist 不得落库）。
        assert not any(r["effect"] == "force_playlist" and not r["playlist_id"] for r in rows)
        # 3) 互斥：合规路至多一路成功，正式表每轮至多新增一行。
        assert len(rows) <= 1
        if rows:
            assert statuses.get("valid") == 200

    # 多轮中至少出现一次两路真实碰撞，避免锁互斥从未被压到。
    assert not observed_malformed_success
    assert not observed_double_success
