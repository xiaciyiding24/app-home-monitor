# -*- coding: utf-8 -*-
"""
cron_fallback.py - 纯标准库 cron 计算（croniter 缺失时的兜底）

v10.8 新增动机：croniter 原先挂在 REQUIRED_DEPS 里，"缺了就跑不起来"，
但 --schedule 实际只用标准五段 cron。本模块实现同一子集，让定时采集在
无 pip 环境（离线机器 / 无管理员权限）下仍可用，croniter 降级为可选项。

支持语法（与 croniter 的常用子集一致）：
  *          任意值
  n          单值
  a-b        区间
  */s        步长
  a-b/s      区间步长
  a,b,c      列表（以上形式可混合）
  月份名 JAN..DEC / 星期名 SUN..SAT（大小写不敏感）

不支持（需要时请安装 croniter）：L、W、#、@daily 等宏、年字段。

day-of-month 与 day-of-week 采用 Vixie cron 语义：两者都被限定时取"或"，
只限定其一时取"与"；两者皆为 * 时每天命中。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import FrozenSet

MONTH_NAMES = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
DOW_NAMES = {
    "sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6,
}

_MAX_YEAR_SPAN = 5   # 5 年内找不到即认为表达式永不触发（如 2 月 30 日）


class CronExprError(ValueError):
    """cron 表达式非法或永不触发"""


def _to_int(token: str, names: dict, field: str) -> int:
    token = token.strip()
    low = token.lower()
    if names and low in names:
        return names[low]
    if not token.lstrip("-").isdigit():
        raise CronExprError(f"{field} 字段无法解析: {token!r}")
    return int(token)


def parse_field(expr: str, lo: int, hi: int, names: dict = None,
                field: str = "") -> FrozenSet[int]:
    """把单个 cron 字段解析成允许值集合"""
    expr = (expr or "").strip()
    if not expr:
        raise CronExprError(f"{field} 字段为空")
    values = set()
    for part in expr.split(","):
        part = part.strip()
        if not part:
            raise CronExprError(f"{field} 字段有空白项: {expr!r}")
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            part = part.strip()
            try:
                step = int(step_s.strip())
            except ValueError:
                raise CronExprError(f"{field} 字段步长非法: {expr!r}")
            if step < 1:
                raise CronExprError(f"{field} 字段步长需 >=1: {expr!r}")
        if part in ("*", "?"):
            start, end = lo, hi
        elif "-" in part:
            a, b = part.split("-", 1)
            start = _to_int(a, names, field)
            end = _to_int(b, names, field)
        else:
            if step != 1:
                raise CronExprError(f"{field} 字段单值不能带步长: {expr!r}")
            start = end = _to_int(part, names, field)
        if start < lo or end > hi:
            raise CronExprError(f"{field} 字段越界 [{lo},{hi}]: {expr!r}")
        if start > end:
            raise CronExprError(f"{field} 字段区间倒序（不支持跨位回绕）: {expr!r}")
        values.update(range(start, end + 1, step))
    if not values:
        raise CronExprError(f"{field} 字段无有效取值: {expr!r}")
    return frozenset(values)


def parse_cron(expr: str) -> dict:
    """解析五段 cron → {minute, hour, dom, month, dow} 值集合 + 两个 * 标志"""
    if not isinstance(expr, str):
        raise CronExprError(f"cron 表达式必须是字符串: {expr!r}")
    parts = expr.split()
    if len(parts) != 5:
        raise CronExprError(f"需要 5 个字段，实际 {len(parts)} 个: {expr!r}")
    minute_s, hour_s, dom_s, month_s, dow_s = parts

    dows = parse_field(dow_s, 0, 7, DOW_NAMES, "day-of-week")
    if 7 in dows:            # cron 里 7 与 0 同为周日
        dows = (dows - {7}) | {0}

    return {
        "minute": parse_field(minute_s, 0, 59, None, "minute"),
        "hour": parse_field(hour_s, 0, 23, None, "hour"),
        "dom": parse_field(dom_s, 1, 31, None, "day-of-month"),
        "month": parse_field(month_s, 1, 12, MONTH_NAMES, "month"),
        "dow": dows,
        "dom_star": dom_s.strip() in ("*", "?"),
        "dow_star": dow_s.strip() in ("*", "?"),
        "raw": expr,
    }


def _day_match(dt: datetime, spec: dict) -> bool:
    dom_ok = dt.day in spec["dom"]
    dow_ok = ((dt.weekday() + 1) % 7) in spec["dow"]   # python Mon=0 → cron Sun=0
    if spec["dom_star"] and spec["dow_star"]:
        return True
    if spec["dom_star"]:
        return dow_ok
    if spec["dow_star"]:
        return dom_ok
    return dom_ok or dow_ok


def _start_of_next_month(dt: datetime) -> datetime:
    if dt.month == 12:
        return dt.replace(year=dt.year + 1, month=1, day=1, hour=0, minute=0)
    return dt.replace(month=dt.month + 1, day=1, hour=0, minute=0)


def next_run(expr: str, base: datetime) -> datetime:
    """返回严格晚于 base 的下一个触发时刻（秒/微秒归零）"""
    spec = parse_cron(expr)
    t = (base + timedelta(minutes=1)).replace(second=0, microsecond=0)
    limit_year = base.year + _MAX_YEAR_SPAN
    while t.year <= limit_year:
        if t.month not in spec["month"]:
            t = _start_of_next_month(t)
            continue
        if not _day_match(t, spec):
            t = (t.replace(hour=0, minute=0) + timedelta(days=1))
            continue
        if t.hour not in spec["hour"]:
            t = (t.replace(minute=0) + timedelta(hours=1))
            continue
        if t.minute not in spec["minute"]:
            t = t + timedelta(minutes=1)
            continue
        return t
    raise CronExprError(f"表达式在 {_MAX_YEAR_SPAN} 年内不会触发: {expr!r}")


def is_available() -> bool:
    """本模块始终可用（纯标准库），保留该函数供调用方与 croniter 探测对称"""
    return True
