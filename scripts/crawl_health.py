# -*- coding: utf-8 -*-
"""
crawl_health.py - 源健康度分析（v10.2 分析强化 E）

回答三个问题：
  1. 本次采集成功率如何？（总览）
  2. 哪些源在连续失败？（降级源清单，连续失败 >= 阈值视为降级）
  3. 失败原因是什么、怎么办？（错误类型分布 + 按错误类型的处置建议）

数据来源：
  - 当前 run：ScrapeResult 列表（error_type 已由 collector/scrape_apps 回填）
  - 历史规律：storage.source_status 表（v10.2 起随 --collect 增量模式写入）；
    传入 storage=None 时退化为"仅本次"分析。

输出 dict 直接喂给 word_exporter 板块 12「源健康度与采集质量」。
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Dict, List, Optional

# 连续失败达到该次数视为"降级源"（需要人工介入）
DEGRADED_THRESHOLD = 3

ERROR_TYPE_CN = {
    "anticrawl": "反爬拦截",
    "network": "网络/超时",
    "browser": "浏览器异常",
    "playwright_missing": "playwright缺失",
    "no_page": "无公开首页",
    "parse": "解析失败",
    "unknown": "未归类",
}

# 按错误类型给出处置建议（Word 报告降级源表与建议清单共用）
_ERROR_RECOMMENDATIONS = {
    "anticrawl": "启用 --proxy 代理、加大采集间隔（delay_range）、依赖 v10.2 UA 池轮换分散指纹",
    "network": "检查本机网络与目标站点可用性；偶发超时可重跑，持续失败考虑降低并发",
    "browser": "运行 python scripts/setup.py 重装 Playwright 浏览器内核",
    "playwright_missing": "pip install playwright && python -m playwright install chromium",
    "no_page": "无公开 Web 首页属预期，建议按报告『手动补充指引』录入素材",
    "parse": "页面结构可能改版：核对 references/选择器配置与 _CAROUSEL_OVERRIDES 精配表",
    "unknown": "开启 --verbose 查看原始错误后补充归类",
}


def recommend_for_error(error_type: str) -> str:
    """按错误类型返回处置建议（未知类型给兜底建议）"""
    return _ERROR_RECOMMENDATIONS.get(error_type, _ERROR_RECOMMENDATIONS["unknown"])


def compute_consecutive_failures(oks_newest_first: List[bool]) -> int:
    """从"最新在前"的成功/失败序列数出截至最新的连续失败次数。

    [False, False, True] → 2；[True, False, False] → 0；[] → 0
    """
    n = 0
    for ok in oks_newest_first:
        if ok:
            break
        n += 1
    return n


def compute_success_rate(oks: List[bool]) -> float:
    """成功率（0-1，四舍五入 3 位）；空序列返回 1.0（无历史视为健康）"""
    if not oks:
        return 1.0
    return round(sum(1 for ok in oks if ok) / len(oks), 3)


def is_degraded(consecutive_failures: int, threshold: int = DEGRADED_THRESHOLD) -> bool:
    """连续失败 >= threshold 判为降级源"""
    return consecutive_failures >= threshold


@dataclass
class SourceHealth:
    """单个数据源的健康画像"""
    source_key: str = ""
    source_name: str = ""
    source_type: str = "app"
    category: str = ""
    ok: bool = True                  # 本次是否成功
    error_type: str = ""             # 本次失败的错误分类
    error_text: str = ""
    consecutive_failures: int = 0    # 含本次在内、最新连续失败次数（仅历史可得）
    recent_success_rate: float = 1.0  # 回看窗口内成功率
    history_runs: int = 0            # 回看窗口内出现次数

    def to_dict(self) -> dict:
        return asdict(self)


def _record_from_result(r) -> SourceHealth:
    """从 ScrapeResult 构建当前 run 的健康记录（不含历史字段）。

    error_type 缺失时（旧调用方未走 v10.2 回填链）自动按 error 文本补分类。
    """
    from scraper import classify_crawl_error
    ok = bool(getattr(r, "success", False))
    error_text = (getattr(r, "error", None) or "") if not ok else ""
    error_type = ""
    if not ok:
        error_type = (getattr(r, "error_type", "") or "") or classify_crawl_error(error_text)
    return SourceHealth(
        source_key=getattr(r, "app_key", "") or "",
        source_name=getattr(r, "app_name", "") or "",
        source_type=getattr(r, "source_type", "app") or "app",
        category=getattr(r, "category", "") or "",
        ok=ok,
        error_type=error_type,
        error_text=error_text,
    )


def _history_by_source(history_rows: List[dict]) -> Dict[str, List[dict]]:
    """把 get_recent_source_status 的行按 source_key 分组（保持时间升序）"""
    by_src: Dict[str, List[dict]] = {}
    for row in history_rows:
        by_src.setdefault(row.get("source_key", ""), []).append(row)
    return by_src


def build_source_health(results: List,
                        storage=None,
                        lookback_runs: int = 10,
                        degraded_threshold: int = DEGRADED_THRESHOLD) -> dict:
    """构建源健康度报告。

    Args:
        results: 当次采集的 ScrapeResult 列表
        storage: RunStorage（None 则不做历史回看）
        lookback_runs: 历史回看的 run 数
        degraded_threshold: 连续失败阈值

    Returns:
        {"generated_at", "lookback_runs", "total_sources", "ok_count", "fail_count",
         "success_rate", "error_type_distribution", "degraded_sources", "records",
         "recommendations"}
    """
    # 当前 run 记录
    records: Dict[str, SourceHealth] = {}
    for r in results or []:
        rec = _record_from_result(r)
        if rec.source_key:
            records[rec.source_key] = rec

    # 历史回看（source_status 表；旧库无该表时静默跳过）
    history_rows: List[dict] = []
    if storage is not None and records:
        try:
            history_rows = storage.get_recent_source_status(last_runs=lookback_runs)
        except Exception:
            history_rows = []

    by_src = _history_by_source(history_rows)
    for key, rec in records.items():
        rows = [row for row in by_src.get(key, [])
                if not (row.get("run_id") is None)]
        if not rows:
            continue
        # 升序序列 → 翻转为"最新在前"数连续失败
        oks_desc = [bool(row.get("ok")) for row in reversed(rows)]
        rec.consecutive_failures = compute_consecutive_failures(oks_desc)
        rec.recent_success_rate = compute_success_rate([bool(row.get("ok")) for row in rows])
        rec.history_runs = len(rows)

    ok_count = sum(1 for rec in records.values() if rec.ok)
    fail_count = len(records) - ok_count
    success_rate = compute_success_rate([rec.ok for rec in records.values()])

    # 错误类型分布（只统计失败源）
    dist: Dict[str, int] = {}
    for rec in records.values():
        if not rec.ok:
            etype = rec.error_type or "unknown"
            dist[etype] = dist.get(etype, 0) + 1

    degraded = [rec for rec in records.values()
                if is_degraded(rec.consecutive_failures, degraded_threshold)]
    degraded.sort(key=lambda rec: (-rec.consecutive_failures, rec.source_name))

    recommendations = {rec.source_key: recommend_for_error(rec.error_type or "unknown")
                       for rec in degraded}

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "lookback_runs": lookback_runs,
        "degraded_threshold": degraded_threshold,
        "total_sources": len(records),
        "ok_count": ok_count,
        "fail_count": fail_count,
        "success_rate": success_rate,
        "error_type_distribution": dist,
        "degraded_sources": [rec.to_dict() for rec in degraded],
        "records": [rec.to_dict() for rec in records.values()],
        "recommendations": recommendations,
    }


def build_source_health_from_storage(storage, last_runs: int = 10,
                                     degraded_threshold: int = DEGRADED_THRESHOLD,
                                     source_type: Optional[str] = None) -> dict:
    """纯历史视角的源健康度（不需要当次 ScrapeResult）。

    v10.8 新增：mcp_server 的 source_health_summary 工具自 v10.7 起就在 import
    这个不存在的函数，调用必抛 ImportError 被 fail-open 吞成 HEALTH_SUMMARY_FAILED
    —— 补上实现，让只读 MCP 客户端能不经浏览器拿到健康度。

    与 build_source_health 输出同构，差别在"本次"取每个源最近一次落库状态：
      - ok / error_type / error_text ← 该源最新一行 source_status
      - consecutive_failures / recent_success_rate / history_runs ← 回看窗口序列

    Args:
        storage: RunStorage 实例
        last_runs: 回看 run 数
        degraded_threshold: 连续失败达到该值判为降级
        source_type: 只看某类源（app/website/media/forum/social），None 为全部

    Returns:
        与 build_source_health 相同的 dict 结构，额外 scope="storage"
    """
    try:
        rows = storage.get_recent_source_status(last_runs=last_runs) or []
    except Exception:
        rows = []
    if source_type:
        rows = [r for r in rows if (r.get("source_type") or "app") == source_type]

    by_src = _history_by_source(rows)
    records: Dict[str, SourceHealth] = {}
    for key, src_rows in by_src.items():
        if not key:
            continue
        latest = src_rows[-1]                      # 分组内按 run ts 升序
        oks_asc = [bool(r.get("ok")) for r in src_rows]
        rec = SourceHealth(
            source_key=key,
            source_name=latest.get("source_name", "") or key,
            source_type=latest.get("source_type", "app") or "app",
            category=latest.get("category", "") or "",
            ok=bool(latest.get("ok")),
            error_type=latest.get("error_type", "") or "",
            error_text=latest.get("error_text", "") or "",
            consecutive_failures=compute_consecutive_failures(list(reversed(oks_asc))),
            recent_success_rate=compute_success_rate(oks_asc),
            history_runs=len(src_rows),
        )
        records[key] = rec

    ok_count = sum(1 for rec in records.values() if rec.ok)
    fail_count = len(records) - ok_count
    dist: Dict[str, int] = {}
    for rec in records.values():
        if not rec.ok:
            etype = rec.error_type or "unknown"
            dist[etype] = dist.get(etype, 0) + 1

    degraded = [rec for rec in records.values()
                if is_degraded(rec.consecutive_failures, degraded_threshold)]
    degraded.sort(key=lambda rec: (-rec.consecutive_failures, rec.source_name))

    run_ids = {r.get("run_id") for r in rows if r.get("run_id") is not None}
    return {
        "scope": "storage",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "lookback_runs": len(run_ids),
        "degraded_threshold": degraded_threshold,
        "total_sources": len(records),
        "ok_count": ok_count,
        "fail_count": fail_count,
        "success_rate": compute_success_rate([rec.ok for rec in records.values()]),
        "error_type_distribution": dist,
        "degraded_sources": [rec.to_dict() for rec in degraded],
        "records": [rec.to_dict() for rec in records.values()],
        "recommendations": {rec.source_key: recommend_for_error(rec.error_type or "unknown")
                            for rec in degraded},
    }


def render_health_summary(health: dict) -> str:
    """控制台一行摘要（run.py 汇总打印用）"""
    if not health or not health.get("total_sources"):
        return "源健康度：无数据"
    n_degraded = len(health.get("degraded_sources") or [])
    dist = health.get("error_type_distribution") or {}
    top_err = max(dist.items(), key=lambda kv: kv[1])[0] if dist else "-"
    return (f"源健康度：成功率 {health['success_rate']:.0%}"
            f"（{health['ok_count']}/{health['total_sources']}），"
            f"降级源 {n_degraded} 个，主要失败原因 {ERROR_TYPE_CN.get(top_err, top_err)}")


def build_status_records(results: List) -> List:
    """把 ScrapeResult 列表转成 SourceStatusRecord 列表（run.py 入库用）。

    放在本模块而非 storage.py，避免 storage 依赖 scraper 的 ScrapeResult 类型。
    """
    from storage import SourceStatusRecord
    from scraper import classify_crawl_error
    ts = datetime.now().isoformat(timespec="seconds")
    out = []
    for r in results or []:
        key = getattr(r, "app_key", "") or ""
        if not key:
            continue
        ok = bool(getattr(r, "success", False))
        error_text = (getattr(r, "error", None) or "") if not ok else ""
        error_type = ""
        if not ok:
            error_type = (getattr(r, "error_type", "") or "") or classify_crawl_error(error_text)
        out.append(SourceStatusRecord(
            source_key=key,
            source_name=getattr(r, "app_name", "") or key,
            source_type=getattr(r, "source_type", "app") or "app",
            category=getattr(r, "category", "") or "",
            ok=ok,
            error_type=error_type,
            error_text=error_text,
            ts=ts,
        ))
    return out
