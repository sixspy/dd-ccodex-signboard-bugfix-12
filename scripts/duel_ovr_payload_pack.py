#!/usr/bin/env python3
"""BUGFIX-12 打压脚本：duel_ovr_payload_pack

两路并发抢同一屏幕的「覆盖载荷校验互斥」：
- malformed 路：force_playlist 不带 playlist_id，修复口径下任何一轮都必须被拒（非 2xx）；
- valid 路：force_playlist 带合法清单号，由同屏写锁互斥，最多一路成功落正式区。

用法（隔离环境运行，读取的是 tests 自建临时库之外的本地 data/app.db）：
  python -I scripts/duel_ovr_payload_pack.py --rounds 20 --base http://127.0.0.1:8000

退出码 0 表示全程满足「败方禁成功 + 正式区无残缺行 + 互斥无双成」。
"""
from __future__ import annotations

import argparse
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from urllib import error, request


def _post(base: str, path: str, payload: dict, token: str) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8")
    req = request.Request(
        base.rstrip("/") + path,
        data=data,
        method="POST",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    try:
        with request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except json.JSONDecodeError:
            body = {}
        return exc.code, body


def _login(base: str, username: str, password: str) -> str:
    status, body = _post(base, "/api/auth/login", {"username": username, "password": password}, "")
    if status != 200:
        raise SystemExit(f"登录失败 {username}: {status} {body}")
    return body["token"]


def _get(base: str, path: str, token: str) -> dict:
    req = request.Request(
        base.rstrip("/") + path,
        headers={"Authorization": f"Bearer {token}"},
    )
    with request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="duel_ovr_payload_pack 覆盖载荷校验互斥打压")
    parser.add_argument("--base", default="http://127.0.0.1:8000")
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument("--screen-code", default="scr_lobby_main")
    parser.add_argument("--playlist-code", default="pl_lobby_day")
    args = parser.parse_args()

    writer_token = _login(args.base, "writer", "writer123")
    admin_token = _login(args.base, "admin", "admin123")
    screens = _get(args.base, "/api/screens", writer_token)["items"]
    screen = next((s for s in screens if s["code"] == args.screen_code), None)
    if not screen:
        raise SystemExit(f"屏幕不存在: {args.screen_code}")
    playlists = _get(args.base, "/api/playlists", writer_token)["items"]
    playlist = next((p for p in playlists if p["code"] == args.playlist_code), None)
    if not playlist:
        raise SystemExit(f"清单不存在: {args.playlist_code}")

    malformed = {"screen_id": screen["id"], "effect": "force_playlist", "playlist_id": None}
    valid = {"screen_id": screen["id"], "effect": "force_playlist", "playlist_id": playlist["id"]}

    malformed_success = 0
    double_success = 0
    valid_success = 0

    for round_idx in range(1, args.rounds + 1):
        barrier = threading.Barrier(2)
        outcomes: list[tuple[str, int]] = []

        def fire(kind: str, token: str, payload: dict) -> None:
            barrier.wait()
            status, _ = _post(args.base, "/api/overrides/official", payload, token)
            outcomes.append((kind, status))

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(fire, "malformed", writer_token, malformed)
            f2 = pool.submit(fire, "valid", admin_token, valid)
            f1.result()
            f2.result()

        statuses = dict(outcomes)
        m_ok = statuses.get("malformed") == 200
        v_ok = statuses.get("valid") == 200
        malformed_success += int(m_ok)
        double_success += int(m_ok and v_ok)
        valid_success += int(v_ok)
        print(
            f"round {round_idx:02d}: malformed={statuses.get('malformed')} "
            f"valid={statuses.get('valid')}"
        )

    # 账实核对：正式区不得残留残缺 force_playlist 行。
    overrides = _get(args.base, "/api/overrides", writer_token)["items"]
    residual = [
        o for o in overrides
        if o["screen_id"] == screen["id"]
        and o["effect"] == "force_playlist"
        and not o["playlist_id"]
    ]

    print("--- duel_ovr_payload_pack 汇总 ---")
    print(f"轮数={args.rounds} 残缺路成功={malformed_success} 合规路成功={valid_success} 双成={double_success}")
    print(f"正式区残缺残留行数={len(residual)}")

    ok = malformed_success == 0 and double_success == 0 and not residual
    print("结果:", "PASS（败方禁成功，互斥成立）" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
