"""审计与辅助查询。"""
from __future__ import annotations

import json
import time
from fastapi import APIRouter, Header

from auth import current_user
from db import connect, rows_to_list

router = APIRouter(prefix="/api/audit", tags=["audit"])


def write_audit(actor: str, action: str, payload: dict) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log(actor,action,payload,created_at) VALUES(?,?,?,?)",
            (actor, action, json.dumps(payload, ensure_ascii=False), time.time()),
        )
        conn.commit()


def write_history(entity_kind: str, entity_id: int, action: str, detail: str, actor: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO change_history(entity_kind,entity_id,action,detail,actor,created_at) VALUES(?,?,?,?,?,?)",
            (entity_kind, entity_id, action, detail, actor, time.time()),
        )
        conn.commit()


def write_override_reject(actor: str, path: str, reason: str, payload: dict) -> None:
    """BUGFIX-12：残缺覆盖被拒写必须留痕，正式区零增但审计可见。"""
    write_audit(
        actor,
        f"override.{path}.rejected",
        {"reason": reason, "payload": payload},
    )
    with connect() as conn:
        conn.execute(
            "INSERT INTO change_history(entity_kind,entity_id,action,detail,actor,created_at) VALUES(?,?,?,?,?,?)",
            (
                "override",
                int(payload.get("screen_id") or 0),
                f"{path}_rejected",
                f"残缺覆盖拒写：{reason}",
                actor,
                time.time(),
            ),
        )
        conn.commit()


def write_override_degraded(screen_id: int, reason: str, actor: str) -> None:
    """BUGFIX-12：求值遇到历史残缺覆盖而降级，必须留痕，禁止静默假绿。"""
    write_audit(
        actor,
        "evaluate.override_degraded",
        {"screen_id": screen_id, "reason": reason},
    )


@router.get("/recent")
def recent(limit: int = 50, authorization: str | None = Header(default=None)):
    current_user(authorization)
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
            (max(1, min(limit, 200)),),
        ).fetchall()
    return {"items": rows_to_list(rows)}
