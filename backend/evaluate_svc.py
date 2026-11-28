"""在线求值：某屏此刻应播什么。"""
from __future__ import annotations

from datetime import datetime
from fastapi import APIRouter, Header, HTTPException

from auth import current_user
from audit_svc import write_override_degraded
from db import connect, rows_to_list
from validators import require_hm, require_positive_int, window_covers

router = APIRouter(prefix="/api/evaluate", tags=["evaluate"])


def _malformed_override_reason(ov) -> str:
    """识别历史残缺覆盖：效果与其必需载荷不匹配时返回降级原因，否则空串。"""
    effect = ov["effect"]
    if effect == "force_playlist" and not ov["playlist_id"]:
        return "残缺强制清单覆盖：缺少清单号，已降级，禁止按强制清单上屏"
    if effect == "force_asset" and not ov["asset_id"]:
        return "残缺强制单素材覆盖：缺少素材号，已降级，禁止按强制素材上屏"
    return ""


@router.post("/screen")
def evaluate_screen(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    screen_id = require_positive_int(body.get("screen_id"), "屏幕编号")
    now_hm = require_hm(body.get("now_hm") or datetime.now().strftime("%H:%M"), "求值时刻")
    weekday = str(body.get("weekday") or datetime.now().isoweekday())
    with connect() as conn:
        screen = conn.execute("SELECT * FROM screens WHERE id=?", (screen_id,)).fetchone()
        if not screen:
            raise HTTPException(404, "屏幕不存在")
        ov = conn.execute(
            "SELECT * FROM overrides WHERE screen_id=? AND official=1 AND active=1 ORDER BY id DESC LIMIT 1",
            (screen_id,),
        ).fetchone()
        if ov:
            # BUGFIX-12：先做效果-载荷联检，残缺覆盖显式降级并留痕，禁止空指针式假绿。
            malformed_reason = _malformed_override_reason(ov)
            if malformed_reason:
                write_override_degraded(screen_id, malformed_reason, user["username"])
                return {
                    "source": "override",
                    "effect": ov["effect"],
                    "degraded": True,
                    "forced": False,
                    "play": None,
                    "reason": malformed_reason,
                    "now_hm": now_hm,
                }
            result = {
                "source": "override",
                "effect": ov["effect"],
                "playlist_id": ov["playlist_id"],
                "asset_id": ov["asset_id"],
                "now_hm": now_hm,
            }
            if ov["effect"] == "force_blank":
                result["play"] = None
            elif ov["effect"] == "force_asset":
                asset = conn.execute("SELECT * FROM assets WHERE id=?", (ov["asset_id"],)).fetchone()
                if not asset:
                    reason = "强制单素材覆盖引用的素材不存在"
                    write_override_degraded(screen_id, reason, user["username"])
                    return {
                        "source": "override",
                        "effect": ov["effect"],
                        "degraded": True,
                        "forced": False,
                        "play": None,
                        "reason": reason,
                        "now_hm": now_hm,
                    }
                result["play"] = {"kind": "asset", "asset": dict(asset), "forced": True}
            elif ov["effect"] == "force_playlist":
                playlist = conn.execute(
                    "SELECT * FROM playlists WHERE id=?", (ov["playlist_id"],)
                ).fetchone()
                if not playlist:
                    reason = "强制清单覆盖引用的清单号不存在"
                    write_override_degraded(screen_id, reason, user["username"])
                    return {
                        "source": "override",
                        "effect": ov["effect"],
                        "degraded": True,
                        "forced": False,
                        "play": None,
                        "reason": reason,
                        "now_hm": now_hm,
                    }
                items = rows_to_list(
                    conn.execute(
                        "SELECT * FROM playlist_items WHERE playlist_id=? ORDER BY seq",
                        (ov["playlist_id"],),
                    ).fetchall()
                )
                result["play"] = {"kind": "playlist", "items": items, "forced": True}
            return result
        pub = conn.execute(
            "SELECT * FROM publications WHERE screen_id=? AND official=1 AND status='published'",
            (screen_id,),
        ).fetchone()
        if not pub:
            return {"source": "empty", "play": None, "now_hm": now_hm, "reason": "无正式发布"}
        window = conn.execute(
            "SELECT * FROM time_windows WHERE id=?",
            (pub["window_id"],),
        ).fetchone()
        if weekday not in set((window["weekdays"] or "").split(",")):
            return {"source": "publication", "play": None, "reason": "非开放星期", "now_hm": now_hm}
        if not window_covers(window["start_hm"], window["end_hm"], now_hm):
            return {"source": "publication", "play": None, "reason": "不在时段窗内", "now_hm": now_hm}
        items = rows_to_list(
            conn.execute(
                """
                SELECT i.*, a.code asset_code, a.title asset_title, a.kind
                FROM playlist_items i JOIN assets a ON a.id=i.asset_id
                WHERE i.playlist_id=? ORDER BY i.seq
                """,
                (pub["playlist_id"],),
            ).fetchall()
        )
        return {
            "source": "publication",
            "version": pub["version"],
            "playlist_id": pub["playlist_id"],
            "window_id": pub["window_id"],
            "play": {"kind": "playlist", "items": items},
            "now_hm": now_hm,
        }
