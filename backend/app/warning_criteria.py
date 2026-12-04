"""活跃预警统一口径（唯一实现）。

历史上「风险仪表板」（``Store.risk_dashboard`` → ``/api/dashboard/risk``）
与「隐患点点位汇总」（``routers/resource.hazard_points_summary`` →
``/api/dashboard/hazard-points``）各自内联了一份
``status in ("已发布", "已研判")`` 判断，两处写法重复且容易漂移。

现在两处入口以及值班接警交班核验域都统一调用本模块：

- 活跃口径固定为状态属于 :data:`ACTIVE_WARNING_STATUSES`
  （``已研判``、``已发布``）；``待研判`` 与 ``已解除`` 不算活跃。
- 所有筛选都保持记录在仓库中的原始顺序，不去重、不重排，
  因此两个原入口的统计值、列表与字段与重构前完全一致。
"""
from __future__ import annotations

from typing import Any, Iterable

#: 视为「当前活跃」的预警状态。
ACTIVE_WARNING_STATUSES: tuple[str, ...] = ("已研判", "已发布")

#: 预警等级由高到低的展示顺序（仅在需要挑选最高等级时使用）。
WARNING_LEVEL_ORDER: tuple[str, ...] = ("红色", "橙色", "黄色", "蓝色")


def is_active_warning(warning: dict[str, Any] | None) -> bool:
    """判断单条预警是否仍处于活跃状态。"""
    if not isinstance(warning, dict):
        return False
    return warning.get("status") in ACTIVE_WARNING_STATUSES


def active_warnings(warnings: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """按原始顺序返回全部活跃预警（同一隐患点的多个警次都保留）。"""
    return [warning for warning in warnings if is_active_warning(warning)]


def first_active_warning(
    warnings: Iterable[dict[str, Any]],
) -> dict[str, Any] | None:
    """返回序列中第一条活跃预警（点位汇总既有「最高预警等级」取首条口径）。"""
    return next((warning for warning in warnings if is_active_warning(warning)), None)


def active_warning_level(
    warnings: Iterable[dict[str, Any]], default: str = "无"
) -> str:
    """点位汇总 ``最高预警等级`` 字段的统一取法。

    重构前实现为 ``active_warnings[0].get("预警等级")``，即该隐患点
    按仓库顺序的第一条活跃预警等级；这里严格保留该行为。
    """
    first = first_active_warning(warnings)
    if first is None:
        return default
    level = first.get("预警等级")
    return str(level) if level else default


def count_active_warnings(warnings: Iterable[dict[str, Any]]) -> int:
    """统计活跃预警条数。"""
    return sum(1 for warning in warnings if is_active_warning(warning))


def warning_level_counts(warnings: Iterable[dict[str, Any]]) -> dict[str, int]:
    """按预警等级统计活跃预警数量（仪表板 ``warning_levels`` 口径）。"""
    counts: dict[str, int] = {}
    for warning in active_warnings(warnings):
        level = warning.get("预警等级", "未知")
        counts[level] = counts.get(level, 0) + 1
    return counts


def is_released_warning(warning: dict[str, Any] | None) -> bool:
    """判断预警是否已经解除（解除已生效）。"""
    return isinstance(warning, dict) and warning.get("status") == "已解除"
