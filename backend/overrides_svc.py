"""单屏覆盖。

BUGFIX-12 修复口径（甲路径，禁止与乙路径混用）：
- 覆盖效果与载荷必须联检：force_playlist 缺清单号 / force_asset 缺素材号一律拒写；
- 载荷联检与正式写库在同一把同屏写锁的互斥区内、同一事务内完成，消除先锁后验的竞态；
- 残缺载荷正式区零增（既有激活行不被静默停用），仅留拒写审计；
- 影子草案与升正复用同一断言，残缺影子不得升正；
- 鉴权维持原样，不在本修范围。
"""
from __future__ import annotations

import time
from fastapi import APIRouter, Header, HTTPException

from audit_svc import write_audit, write_history, write_override_reject
from auth import current_user, require_writer
from db import connect, rows_to_list
from locks import acquire, release
from playlists_svc import require_asset_ref, require_playlist_ref
from policies import assert_override_payload
from screens_svc import require_screen_ref
from validators import require_effect, require_positive_int

router = APIRouter(prefix="/api/overrides", tags=["overrides"])


@router.get("")
def list_overrides(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = rows_to_list(
            conn.execute(
                """
                SELECT o.*, s.code screen_code
                FROM overrides o JOIN screens s ON s.id=o.screen_id
                WHERE o.official=1
                ORDER BY o.id DESC
                """
            ).fetchall()
        )
    return {"items": rows}


@router.get("/shadows")
def list_shadows(authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = rows_to_list(conn.execute("SELECT * FROM override_shadows ORDER BY id DESC").fetchall())
    return {"items": rows}


def _validate_override_payload(conn, effect: str, playlist_id, asset_id) -> None:
    """效果-载荷联检 + 引用账实核对，全部在调用方事务/互斥区内执行。"""
    assert_override_payload(effect, playlist_id, asset_id)
    if effect == "force_playlist":
        require_playlist_ref(conn, playlist_id)
    elif effect == "force_asset":
        require_asset_ref(conn, asset_id)


@router.post("/official")
def override_official(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    screen_id = require_positive_int(body.get("screen_id"), "屏幕编号")
    effect = require_effect(body.get("effect"))
    playlist_id = body.get("playlist_id")
    asset_id = body.get("asset_id")
    lock_key = f"override:{screen_id}"
    acquire(lock_key, user["username"])
    try:
        with connect() as conn:
            # 先核对屏幕账实，再在同一事务/互斥区内做效果-载荷联检与写库：
            # 校验与写入之间不存在让出锁的窗口，败方（残缺载荷）禁成功。
            require_screen_ref(conn, screen_id)
            try:
                _validate_override_payload(conn, effect, playlist_id, asset_id)
            except HTTPException as exc:
                conn.rollback()
                write_override_reject(
                    user["username"],
                    "official",
                    str(exc.detail),
                    {
                        "screen_id": screen_id,
                        "effect": effect,
                        "playlist_id": playlist_id,
                        "asset_id": asset_id,
                    },
                )
                raise
            count_before = conn.execute(
                "SELECT COUNT(*) c FROM overrides WHERE screen_id=? AND official=1",
                (screen_id,),
            ).fetchone()["c"]
            conn.execute(
                "UPDATE overrides SET active=0 WHERE screen_id=? AND official=1",
                (screen_id,),
            )
            cur = conn.execute(
                "INSERT INTO overrides(screen_id,effect,playlist_id,asset_id,note,official,active,created_at,created_by) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    screen_id,
                    effect,
                    playlist_id,
                    asset_id,
                    body.get("note") or "",
                    1,
                    1,
                    time.time(),
                    user["username"],
                ),
            )
            oid = cur.lastrowid
            # 同事务跨表账实：正式覆盖行数只能净增一行且载荷与效果一致。
            count_after = conn.execute(
                "SELECT COUNT(*) c FROM overrides WHERE screen_id=? AND official=1",
                (screen_id,),
            ).fetchone()["c"]
            if count_after != count_before + 1:
                conn.rollback()
                raise HTTPException(500, "覆盖账实核对失败，事务回滚")
            conn.commit()
        write_history("override", oid, "official", effect, user["username"])
        write_audit(user["username"], "override.official", {"id": oid})
        return {"id": oid, "path": "official"}
    finally:
        release(lock_key, user["username"])


@router.post("/shadow")
def override_shadow(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    screen_id = require_positive_int(body.get("screen_id"), "屏幕编号")
    effect = require_effect(body.get("effect"))
    playlist_id = body.get("playlist_id")
    asset_id = body.get("asset_id")
    with connect() as conn:
        require_screen_ref(conn, screen_id)
        try:
            _validate_override_payload(conn, effect, playlist_id, asset_id)
        except HTTPException as exc:
            conn.rollback()
            write_override_reject(
                user["username"],
                "shadow",
                str(exc.detail),
                {
                    "screen_id": screen_id,
                    "effect": effect,
                    "playlist_id": playlist_id,
                    "asset_id": asset_id,
                },
            )
            raise
        cur = conn.execute(
            "INSERT INTO override_shadows(screen_id,effect,playlist_id,asset_id,note,status,created_at,created_by) VALUES(?,?,?,?,?,?,?,?)",
            (
                screen_id,
                effect,
                playlist_id,
                asset_id,
                body.get("note") or "",
                "open",
                time.time(),
                user["username"],
            ),
        )
        sid = cur.lastrowid
        conn.commit()
    return {"id": sid, "path": "shadow"}


@router.post("/shadow/{shadow_id}/promote")
def promote_override(shadow_id: int, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    with connect() as conn:
        sh = conn.execute("SELECT * FROM override_shadows WHERE id=?", (shadow_id,)).fetchone()
        if not sh or sh["status"] != "open":
            raise HTTPException(409, "影子不可升正")
        screen_id = sh["screen_id"]
    lock_key = f"override:{screen_id}"
    acquire(lock_key, user["username"])
    try:
        with connect() as conn:
            sh = conn.execute("SELECT * FROM override_shadows WHERE id=?", (shadow_id,)).fetchone()
            # 升正前在互斥区内重新联检：历史残缺影子不得升入正式区。
            _validate_override_payload(conn, sh["effect"], sh["playlist_id"], sh["asset_id"])
            conn.execute(
                "UPDATE overrides SET active=0 WHERE screen_id=? AND official=1",
                (screen_id,),
            )
            cur = conn.execute(
                "INSERT INTO overrides(screen_id,effect,playlist_id,asset_id,note,official,active,created_at,created_by) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    sh["screen_id"],
                    sh["effect"],
                    sh["playlist_id"],
                    sh["asset_id"],
                    sh["note"],
                    1,
                    1,
                    time.time(),
                    user["username"],
                ),
            )
            oid = cur.lastrowid
            conn.execute("UPDATE override_shadows SET status='promoted' WHERE id=?", (shadow_id,))
            conn.commit()
        write_history("override", oid, "promote_shadow", sh["effect"], user["username"])
        return {"id": oid, "path": "shadow_promote"}
    finally:
        release(lock_key, user["username"])
