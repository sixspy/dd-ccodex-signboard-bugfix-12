"""写入策略与风险闸。"""
from __future__ import annotations

from fastapi import HTTPException


def assert_zone_risk_for_outdoor(zone_type: str, risk_level: int) -> None:
    if zone_type == "outdoor" and risk_level < 3:
        raise HTTPException(400, "室外分区风险等级至少为 3")


def assert_playlist_ready(status: str) -> None:
    if status != "ready":
        raise HTTPException(409, "仅可播清单可发布上屏")


def assert_window_open(status: str) -> None:
    if status != "open":
        raise HTTPException(409, "时段窗未开放，禁止发布")


def assert_screen_online(status: str) -> None:
    if status == "maintenance":
        raise HTTPException(409, "维保中的屏幕禁止发布")


def assert_asset_ready(status: str) -> None:
    if status != "ready":
        raise HTTPException(409, "仅可播素材可进入清单")


def assert_resolution_compatible(screen_res: str, asset_res: str) -> None:
    if screen_res != asset_res and not asset_res.startswith(screen_res.split("x")[0]):
        # 允许同宽不同高的宽松匹配；完全无关则拒绝
        sw = screen_res.split("x")[0]
        aw = asset_res.split("x")[0]
        if sw != aw:
            raise HTTPException(409, "素材分辨率与屏幕不兼容")


def assert_override_payload(effect: str, playlist_id, asset_id) -> None:
    """覆盖效果与载荷联检：效果与其必需载荷必须同时成立，禁止残缺覆盖。

    - force_playlist 必须带有效清单号；
    - force_asset 必须带有效素材号；
    - force_blank 不得夹带清单/素材载荷。
    正式口与影子口共用同一断言，甲/乙两路不得各跑一套口径。
    """
    if effect == "force_playlist":
        if not _is_positive_id(playlist_id):
            raise HTTPException(400, "强制清单覆盖必须携带清单号")
        if asset_id not in (None, ""):
            raise HTTPException(400, "强制清单覆盖不得夹带素材号")
    elif effect == "force_asset":
        if not _is_positive_id(asset_id):
            raise HTTPException(400, "强制单素材覆盖必须携带素材号")
        if playlist_id not in (None, ""):
            raise HTTPException(400, "强制单素材覆盖不得夹带清单号")
    elif effect == "force_blank":
        if playlist_id not in (None, "") or asset_id not in (None, ""):
            raise HTTPException(400, "强制空屏不得携带清单或素材载荷")


def _is_positive_id(value) -> bool:
    try:
        return int(value) >= 1
    except (TypeError, ValueError):
        return False


POLICY_NOTES = [
    "客户可见区发布须有变更历史可追溯",
    "紧急撤屏后正式发布版本不得静默回写",
    "单屏覆盖激活时求值优先覆盖条目",
    "影子草案升正前正式区零改",
    "维保屏幕只允许查看不可发布",
]
