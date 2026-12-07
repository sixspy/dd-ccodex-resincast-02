"""开切：硬度样未回禁盖脱模合格（主链路已落地，resincast-02 甲写法）。"""
from __future__ import annotations

from backend.open_cuts import register


@register("hardness_before_release")
def enforce_stub(ctx: dict) -> None:
    """主链路：backend.qa.hardness.try_mark_release 同一事务内过回样闸并原子升正。"""
    return None


def describe() -> str:
    return "硬度样未回禁盖脱模合格"
