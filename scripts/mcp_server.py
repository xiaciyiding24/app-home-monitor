#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mcp_server.py - app-home-monitor MCP 服务器（v10.7 新增）

通过 Model Context Protocol 暴露本 skill 的核心能力：
- 列出可监控的金融数据源（按类别/全部）
- 查询单个应用配置（URL、爬取难度、是否需要 JS 渲染）
- 解析用户输入的 APP 列表（中文名/英文名/类别）
- 检查环境依赖（Python/pip/Chromium/字体/OCR/视觉模型）
- 预览监控范围（不算真正爬取，只统计）
- 查询历史 run（从 sqlite 数据库）
- 报告数据可用性（数据库/缓存/媒体）
- 触发轻度后台任务（健康检查）

设计原则：
- 不需 Playwright/浏览器启动（mcp tools 是 readonly + 控制信号，避免 MCP client 阻塞）
- 全部函数纯 fail-open（异常返回结构化错误而非 raise）
- tools 输入参数严格 JSON schema（便于 MCP client 自动校验）

启动方式：
    python scripts/mcp_server.py                      # 默认 HTTP，127.0.0.1:8765
    python scripts/mcp_server.py --transport http --port 8765
    python scripts/mcp_server.py --transport stdio    # 零依赖可跑（见下）
    python scripts/mcp_server.py --test               # 自检，不启服务

依赖：
    两种方式都不需要额外包：HTTP 走标准库 http.server，stdio 走内置行分隔
    JSON-RPC 2.0 实现。装了官方 SDK（pip install mcp）时 stdio 自动改用 SDK。

注意：本文件设计面向 MCP 协议，**只读 + 控制信号**——实际爬取请走
run.py --apps / --preset 模式，避免 MCP 同步阻塞。
"""

from __future__ import annotations

import os
import sys
import json
import time
import argparse
from pathlib import Path
from typing import Dict, List, Optional, Any

# v10.7 防御：禁用 .pyc 生成
sys.dont_write_bytecode = True

SCRIPTS_DIR = Path(__file__).resolve().parent
BASE_DIR = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))


# ============================================================
# 通用工具
# ============================================================
def _ok(**kwargs) -> Dict[str, Any]:
    """成功响应包"""
    return {"ok": True, **kwargs}


def _err(code: str, msg: str, **kwargs) -> Dict[str, Any]:
    return {"ok": False, "error_code": code, "error_msg": msg, **kwargs}


def _run_row(row: Any) -> Dict[str, Any]:
    """storage 的 RunRecord → JSON 可序列化 dict。

    list_runs 返回的是 dataclass 对象，直接塞进响应会让 stdio/HTTP 帧在
    json.dumps 处抛 TypeError（v10.7 的 list_recent_runs 即栽在这里）。
    """
    import dataclasses
    if isinstance(row, dict):
        return dict(row)
    if dataclasses.is_dataclass(row):
        return dataclasses.asdict(row)
    return {"value": str(row)}


# ============================================================
# Tool 1: 列出全部数据源
# ============================================================
def list_sources(
    source_type: Optional[str] = None,
    category: Optional[str] = None,
    scrapable: Optional[str] = None,
    keyword: Optional[str] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """列出全部可监控的金融数据源（可过滤 source_type / category / scrapable）。

    Args:
        source_type: 数据源类型筛选（app/website/media/forum/social）
        category: 类别筛选（基金销售/银行/券商 等）
        scrapable: 爬取难度筛选（full/partial/none）
        keyword: 关键词模糊搜索（中文名/key）
        limit: 返回数量上限（默认 100）

    Returns:
        {"ok": True, "count": N, "sources": [{key, name, category, url, scrapable, source_type, ...}]}
    """
    try:
        from app_registry import all_configs, CATEGORY_ORDER

        all_src = all_configs()
        items = []
        for key, cfg in all_src.items():
            if source_type and cfg.source_type != source_type:
                continue
            if category and cfg.category != category:
                continue
            if scrapable and cfg.scrapable != scrapable:
                continue
            if keyword:
                kw_lower = keyword.lower()
                if kw_lower not in key.lower() and kw_lower not in cfg.name.lower():
                    continue
            items.append({
                "key": key,
                "name": cfg.name,
                "category": cfg.category,
                "url": cfg.url,
                "scrapable": cfg.scrapable,
                "source_type": cfg.source_type,
                "needs_js": cfg.needs_js,
                "ua_type": cfg.ua_type,
                "notes": (cfg.notes or "")[:120],
            })
            if len(items) >= limit:
                break

        return _ok(
            count=len(items),
            total=len(all_src),
            categories=CATEGORY_ORDER,
            sources=items,
        )
    except Exception as e:
        return _err("LIST_SOURCES_FAILED", str(e))


# ============================================================
# Tool 2: 获取单个应用详细配置
# ============================================================
def get_source_config(key: str) -> Dict[str, Any]:
    """获取单个数据源的完整配置。

    Args:
        key: 数据源 key（如 "tiantian_fund"、"招商银行" 等中文名）

    Returns:
        完整 AppConfig + 可解析的 expand_app_pages 展开 URL 列表
    """
    try:
        from app_registry import all_configs, expand_app_pages, resolve_sources

        all_src = all_configs()
        # 先按 key 找，再按中文名/简称兜底
        if key in all_src:
            cfg = all_src[key]
        else:
            resolved = resolve_sources(key)
            if not resolved:
                return _err("KEY_NOT_FOUND", f"未找到数据源: {key}")
            cfg = list(resolved.values())[0]

        return _ok(
            key=cfg.key,
            name=cfg.name,
            category=cfg.category,
            url=cfg.url,
            scrapable=cfg.scrapable,
            source_type=cfg.source_type,
            needs_js=cfg.needs_js,
            ua_type=cfg.ua_type,
            render_wait=cfg.render_wait,
            product_selector=cfg.product_selector,
            carousel_selector=cfg.carousel_selector,
            pages=cfg.pages,
            manual_hint=cfg.manual_hint,
            notes=cfg.notes,
            expanded_urls=expand_app_pages(cfg),
        )
    except Exception as e:
        return _err("GET_CONFIG_FAILED", str(e))


# ============================================================
# Tool 3: 解析用户输入的 APP/类别/别名
# ============================================================
def resolve_apps(spec: str) -> Dict[str, Any]:
    """解析用户输入的 app/类别/别名 → 实际数据源列表。

    Args:
        spec: 用户输入（支持中文名/英文 key/类别名/逗号分隔多选/"all"）

    Returns:
        解析后的数据源列表 + 未识别的输入
    """
    try:
        # 优先用 resolve_apps（支持银行/券商/招行 等别名），fallback resolve_sources
        from app_registry import resolve_apps as _resolve_apps, resolve_sources
        cfgs = _resolve_apps(spec)
        # 如果只匹配了 app 不全，再尝试 resolve_sources 拉 extras（media/forum/social）
        if not cfgs or spec.strip().lower() in ("all",) or "财经" in spec or "媒体" in spec:
            sources = resolve_sources(spec)
            for k, c in sources.items():
                cfgs.setdefault(k, c)
        return _ok(
            spec=spec,
            count=len(cfgs),
            apps=[
                {
                    "key": c.key,
                    "name": c.name,
                    "category": c.category,
                    "url": c.url,
                    "scrapable": c.scrapable,
                }
                for c in cfgs.values()
            ],
        )
    except Exception as e:
        return _err("RESOLVE_FAILED", str(e))


# ============================================================
# Tool 4: 检测环境
# ============================================================
def check_env() -> Dict[str, Any]:
    """检测 app-home-monitor 运行所需环境。

    Returns:
        各项就绪状态（python/pip_deps/chromium/tesseract/fonts/tessdata/vision_key）
    """
    try:
        from errors import (check_python, check_pip_deps, check_chromium,
                            check_tesseract, check_fonts, check_tessdata)

        result = {}
        try:
            result["python"] = {"ok": True, "version": check_python()}
        except Exception as e:
            result["python"] = {"ok": False, "error": str(e)}

        try:
            status = check_pip_deps()
            result["pip_deps"] = {"ok": True, "count": len(status)}
        except Exception as e:
            result["pip_deps"] = {"ok": False, "error": str(e)}

        try:
            result["chromium"] = {"ok": bool(check_chromium())}
        except Exception as e:
            result["chromium"] = {"ok": False, "error": str(e)}

        try:
            result["tesseract"] = {"ok": True, "version": check_tesseract()}
        except Exception as e:
            result["tesseract"] = {"ok": False, "error": str(e)}

        try:
            check_fonts(str(BASE_DIR / "assets" / "fonts"))
            result["fonts"] = {"ok": True}
        except Exception as e:
            result["fonts"] = {"ok": False, "error": str(e)}

        try:
            check_tessdata(str(BASE_DIR / "assets" / "tessdata"))
            result["tessdata"] = {"ok": True}
        except Exception as e:
            result["tessdata"] = {"ok": False, "error": str(e)}

        result["vision_key"] = {"ok": bool(os.environ.get("VISION_API_KEY"))}

        all_ok = all(v.get("ok") for v in result.values())
        return _ok(env_ready=all_ok, checks=result)
    except Exception as e:
        return _err("ENV_CHECK_FAILED", str(e))


# ============================================================
# Tool 5: 预览监控范围（不实际爬取）
# ============================================================
def preview_scope(spec: str, db_path: str = "data/monitor.db") -> Dict[str, Any]:
    """预览监控范围与历史数据可用性。

    Args:
        spec: 与 run.py --apps 相同的输入格式
        db_path: 数据库路径（用于历史数据可用性查询）

    Returns:
        将要监控的 app 数量 + 类别分布 + 历史 run 数
    """
    try:
        from app_registry import resolve_apps as _resolve_apps, resolve_sources
        from collections import Counter

        cfgs = _resolve_apps(spec)
        if not cfgs or spec.strip().lower() in ("all",) or "财经" in spec or "媒体" in spec:
            sources = resolve_sources(spec)
            for k, c in sources.items():
                cfgs.setdefault(k, c)
        if not cfgs:
            return _err("EMPTY_SCOPE", f"无有效数据源: {spec}")

        cat_dist = Counter(c.category for c in cfgs.values())
        type_dist = Counter(c.source_type for c in cfgs.values())
        scrapable_dist = Counter(c.scrapable for c in cfgs.values())

        # 历史 run 数（数据库可访问时）
        historical_runs = 0
        latest_run_time = None
        db_ok = False
        db_full = BASE_DIR / db_path
        if db_full.exists():
            try:
                from storage import RunStorage
                storage = RunStorage(str(db_full))
                try:
                    runs = storage.list_runs(limit=100)
                    historical_runs = len(runs)
                    # RunRecord 是 dataclass 且时间字段名为 ts —— 此前按 dict
                    # 的 "timestamp" 取值，latest_run_time 永远是 None
                    if runs:
                        latest_run_time = _run_row(runs[0]).get("ts", "")
                    db_ok = True
                finally:
                    storage.close()
            except Exception:
                db_ok = False

        return _ok(
            spec=spec,
            total=len(cfgs),
            category_dist=dict(cat_dist),
            source_type_dist=dict(type_dist),
            scrapable_dist=dict(scrapable_dist),
            db_ok=db_ok,
            db_path=str(db_full),
            historical_runs=historical_runs,
            latest_run_time=latest_run_time,
            estimated_duration_min=round(len(cfgs) * 5 / 60, 1),  # 经验值
        )
    except Exception as e:
        return _err("PREVIEW_FAILED", str(e))


# ============================================================
# Tool 6: 查询历史 run
# ============================================================
def list_recent_runs(db_path: str = "data/monitor.db", limit: int = 10) -> Dict[str, Any]:
    """列出最近 N 次 run（来自 sqlite）。

    Args:
        db_path: 数据库路径
        limit: 返回数量

    Returns:
        run 列表（id, timestamp, apps_spec, success_count, failure_count 等）
    """
    try:
        db_full = BASE_DIR / db_path
        if not db_full.exists():
            return _err("DB_NOT_FOUND", f"数据库不存在: {db_full}（请先 --collect 跑一次）")
        from storage import RunStorage
        storage = RunStorage(str(db_full))
        try:
            runs = storage.list_runs(limit=limit)
        finally:
            storage.close()
        return _ok(count=len(runs), runs=[_run_row(r) for r in runs])
    except Exception as e:
        return _err("LIST_RUNS_FAILED", str(e))


# ============================================================
# Tool 7: 搜索可用源
# ============================================================
def list_search_sources() -> Dict[str, Any]:
    """列出支持定向搜索的源（带 search_url 模板的 media/forum/social）。"""
    try:
        from app_registry import all_configs
        all_src = all_configs()
        targets = [
            {"key": k, "name": c.name, "category": c.category,
             "source_type": c.source_type, "search_url": c.search_url}
            for k, c in all_src.items()
            if c.search_url and c.search_url.strip()
        ]
        return _ok(count=len(targets), sources=targets)
    except Exception as e:
        return _err("LIST_SEARCH_FAILED", str(e))


# ============================================================
# Tool 8: 机构归因查询
# ============================================================
def attribute_orgs(text: str, limit: int = 10) -> Dict[str, Any]:
    """对文本进行金融机构实体归因（识别提到的机构与频次）。

    Args:
        text: 待分析文本
        limit: 返回 Top N 机构

    Returns:
        机构提及排行 [{name, count, samples}]
    """
    try:
        from entity_attribution import (attribute_counts, attribute_orgs as _attr_names)

        # 频次 + 出现机构列表（用于样例句提取）
        counts = attribute_counts(text)
        names = _attr_names(text)
        sorted_ents = sorted(counts.items(), key=lambda kv: -kv[1])[:limit]

        # 每个机构给一条样例句（从文本中找第一次出现的上下文）
        def _find_sample(org_name: str) -> str:
            idx = text.find(org_name)
            if idx < 0:
                return ""
            start = max(0, idx - 10)
            end = min(len(text), idx + len(org_name) + 20)
            return text[start:end].strip()

        return _ok(
            count=len(sorted_ents),
            total_unique_orgs=len(names),
            top_entities=[
                {
                    "name": name,
                    "count": info,
                    "sample": _find_sample(name),
                }
                for name, info in sorted_ents
            ],
        )
    except Exception as e:
        return _err("ATTRIBUTE_FAILED", str(e))


# ============================================================
# Tool 9: 获取最佳预设（小白套餐）
# ============================================================
def list_presets() -> Dict[str, Any]:
    """列出所有预设套餐（beginner/fund_sales/third_party 等）。"""
    try:
        from app_registry import (BEGINNER_PRESET, PRESET_ALIASES,
                                   get_preset_apps)
        presets = {
            "beginner": {
                "name": "小白套餐",
                "apps": list(BEGINNER_PRESET),
                "estimated_min": 5,
                "description": "8 家主流基金销售类 APP，3-8 分钟",
            },
            "fund_sales": {
                "name": "基金销售",
                "apps": get_preset_apps("fund_sales"),
                "estimated_min": 15,
                "description": "全部基金销售类（22+ 家）",
            },
            "third_party": {
                "name": "第三方销售",
                "apps": get_preset_apps("third_party"),
                "estimated_min": 10,
                "description": "第三方销售类（6 家）",
            },
            "internet_finance": {
                "name": "互联网理财",
                "apps": get_preset_apps("internet_finance"),
                "estimated_min": 10,
                "description": "互联网理财类（9 家）",
            },
            "full_market": {
                "name": "全量机构",
                "apps": get_preset_apps("full_market"),
                "estimated_min": 180,
                "description": (f"第三方销售+券商+六类银行全量（{len(get_preset_apps('full_market'))} 家，"
                                "按注册表实数取）"),
            },
        }
        return _ok(count=len(presets), presets=presets,
                    alias_map={k: v for k, v in PRESET_ALIASES.items()
                                   if k in ["推荐", "小白", "小白套餐", "beginner", "主流"]})
    except Exception as e:
        return _err("LIST_PRESETS_FAILED", str(e))


# ============================================================
# Tool 10: 数据源健康度（最近状态）
# ============================================================
def source_health_summary(db_path: str = "data/monitor.db") -> Dict[str, Any]:
    """从数据库统计最近 run 的源健康度（成功率/失败原因分布）。"""
    try:
        from storage import RunStorage
        from crawl_health import build_source_health_from_storage

        db_full = BASE_DIR / db_path
        if not db_full.exists():
            return _err("DB_NOT_FOUND", f"数据库不存在: {db_full}")
        storage = RunStorage(str(db_full))
        try:
            report = build_source_health_from_storage(storage)
        finally:
            storage.close()
        return _ok(**report)
    except Exception as e:
        return _err("HEALTH_SUMMARY_FAILED", str(e))


# ============================================================
# Tool 11: 时间窗深度分析（等价 CLI --query，只读数据库）
# ============================================================
def query_window(since: str = None, until: str = None, keyword: str = None,
                 source_type: str = None, match_mode: str = "substring",
                 db_path: str = "data/monitor.db",
                 render_text: bool = False) -> Dict[str, Any]:
    """按时间窗聚合已入库数据并跑深度分析（机构曝光榜/热帖榜/情感分布/按源聚合）。

    与 run.py --query 同一套引擎，不启动浏览器。

    Args:
        since / until: 时间边界（"2026-10-01" / "2026-10-01 09:00" / "-7d"）
        keyword: 内容过滤词（空=不过滤）
        source_type: app / website / media / forum / social
        match_mode: substring（默认）/ regex / fuzzy
        render_text: True 时额外返回排好版的文本
        db_path: 数据库路径
    """
    try:
        from storage import RunStorage
        from query_engine import query_range, render_range_report

        db_full = BASE_DIR / db_path
        if not db_full.exists():
            return _err("DB_NOT_FOUND", f"数据库不存在: {db_full}（请先跑 --collect）")
        storage = RunStorage(str(db_full))
        try:
            report = query_range(storage, since=since, until=until,
                                 source_type=source_type, keyword=keyword,
                                 match_mode=match_mode)
        finally:
            storage.close()

        out = _ok(
            since=report.since, until=report.until, keyword=report.keyword,
            match_mode=report.match_mode,
            run_count=report.run_count,
            news_count=len(report.news), post_count=len(report.posts),
            text_ad_count=len(report.text_ads), frame_count=len(report.frames),
            video_count=len(report.videos),
            org_exposure=report.org_exposure[:20],
            top_posts=report.top_posts[:20],
            sentiment_dist=report.sentiment_dist,
            source_agg=report.source_agg[:20],
        )
        if render_text:
            out["text"] = render_range_report(report)
        return out
    except Exception as e:
        return _err("QUERY_WINDOW_FAILED", str(e))


# ============================================================
# Tool 12: 两次 run 差异（等价 CLI 对比趋势）
# ============================================================
def diff_runs_summary(base_run_id: int, new_run_id: int,
                      db_path: str = "data/monitor.db",
                      limit: int = 30) -> Dict[str, Any]:
    """对比两次 run 的差异，返回变化类型计数 + 前 N 条明细。"""
    try:
        from dataclasses import asdict
        from storage import RunStorage
        from diff_engine import diff_runs, summarize_diffs

        db_full = BASE_DIR / db_path
        if not db_full.exists():
            return _err("DB_NOT_FOUND", f"数据库不存在: {db_full}（请先跑 --collect）")
        storage = RunStorage(str(db_full))
        try:
            diffs = diff_runs(storage, int(base_run_id), int(new_run_id))
        finally:
            storage.close()
        return _ok(
            base_run_id=base_run_id, new_run_id=new_run_id,
            total=len(diffs), by_change_type=summarize_diffs(diffs),
            items=[asdict(d) for d in diffs[:max(0, int(limit))]],
        )
    except Exception as e:
        return _err("DIFF_FAILED", str(e))


# ============================================================
# Tool 13: 单源多期趋势
# ============================================================
def app_trend(app_key: str, db_path: str = "data/monitor.db",
              n_runs: int = 5) -> Dict[str, Any]:
    """某个源最近 N 次 run 的帧数/产品数/主题趋势序列。"""
    try:
        from storage import RunStorage
        from diff_engine import diff_trend

        db_full = BASE_DIR / db_path
        if not db_full.exists():
            return _err("DB_NOT_FOUND", f"数据库不存在: {db_full}（请先跑 --collect）")
        key = (app_key or "").strip()
        if not key:
            return _err("EMPTY_KEY", "app_key 不能为空")
        storage = RunStorage(str(db_full))
        try:
            trend = diff_trend(storage, key, n_runs=int(n_runs))
        finally:
            storage.close()
        return _ok(**trend)
    except Exception as e:
        return _err("APP_TREND_FAILED", str(e))


# ============================================================
# Tool 14: 同类别广告强度多期趋势
# ============================================================
def competitor_trend(app_keys: Optional[List[str]] = None,
                     db_path: str = "data/monitor.db",
                     max_runs: int = 8) -> Dict[str, Any]:
    """逐 run 复算各源四维广告强度分，输出升榜/降榜。"""
    try:
        from storage import RunStorage
        from competitor_comparator import intensity_trend

        db_full = BASE_DIR / db_path
        if not db_full.exists():
            return _err("DB_NOT_FOUND", f"数据库不存在: {db_full}（请先跑 --collect）")
        storage = RunStorage(str(db_full))
        try:
            out = intensity_trend(storage, app_keys=app_keys or None,
                                  max_runs=int(max_runs))
        finally:
            storage.close()
        return _ok(**out)
    except Exception as e:
        return _err("COMPETITOR_TREND_FAILED", str(e))


# ============================================================
# Tool 注册表（MCP protocol tools）
# ============================================================
TOOLS_REGISTRY = {
    "list_sources": {
        "func": list_sources,
        "description": "列出全部可监控的金融数据源（按类别/类型/爬取难度过滤）",
        "input_schema": {
            "type": "object",
            "properties": {
                "source_type": {"type": "string",
                    "enum": ["app", "website", "media", "forum", "social"],
                    "description": "数据源类型筛选（可选）"},
                "category": {"type": "string",
                    "description": "类别筛选，如基金销售/银行/券商（可选）"},
                "scrapable": {"type": "string",
                    "enum": ["full", "partial", "none"],
                    "description": "爬取难度筛选（可选）"},
                "keyword": {"type": "string",
                    "description": "关键词模糊搜索（中文名/key）"},
                "limit": {"type": "integer", "default": 100,
                    "description": "返回数量上限"},
            },
            "required": [],
        },
    },
    "get_source_config": {
        "func": get_source_config,
        "description": "获取单个数据源的完整配置（URL/选择器/爬取策略等）",
        "input_schema": {
            "type": "object",
            "properties": {
                "key": {"type": "string", "description": "数据源 key 或中文名"},
            },
            "required": ["key"],
        },
    },
    "resolve_apps": {
        "func": resolve_apps,
        "description": "解析用户输入的 app 列表（支持中文名/英文 key/类别）",
        "input_schema": {
            "type": "object",
            "properties": {
                "spec": {"type": "string", "description": "用户输入，如 '天天基金,招行'"},
            },
            "required": ["spec"],
        },
    },
    "check_env": {
        "func": check_env,
        "description": "检测 app-home-monitor 运行所需环境（Python/pip/Chromium/字体等）",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    "preview_scope": {
        "func": preview_scope,
        "description": "预览监控范围（不爬取，仅统计 + 估算耗时）",
        "input_schema": {
            "type": "object",
            "properties": {
                "spec": {"type": "string", "description": "app 规格（同 run.py --apps）"},
                "db_path": {"type": "string", "default": "data/monitor.db"},
            },
            "required": ["spec"],
        },
    },
    "list_recent_runs": {
        "func": list_recent_runs,
        "description": "列出最近 N 次 run（从 sqlite）",
        "input_schema": {
            "type": "object",
            "properties": {
                "db_path": {"type": "string", "default": "data/monitor.db"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": [],
        },
    },
    "list_search_sources": {
        "func": list_search_sources,
        "description": "列出支持定向搜索的源（带 search_url 模板）",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    "attribute_orgs": {
        "func": attribute_orgs,
        "description": "对文本进行金融机构实体归因（识别提到的机构与频次）",
        "input_schema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "待分析文本"},
                "limit": {"type": "integer", "default": 10},
            },
            "required": ["text"],
        },
    },
    "list_presets": {
        "func": list_presets,
        "description": "列出全部预设套餐（小白套餐/基金销售 等）",
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    "source_health_summary": {
        "func": source_health_summary,
        "description": "从数据库统计最近 run 的源健康度",
        "input_schema": {
            "type": "object",
            "properties": {
                "db_path": {"type": "string", "default": "data/monitor.db"},
            },
            "required": [],
        },
    },
    "query_window": {
        "func": query_window,
        "description": "时间窗深度分析（同 CLI --query）：机构曝光榜/热帖榜/情感分布/按源聚合，只读数据库",
        "input_schema": {
            "type": "object",
            "properties": {
                "since": {"type": "string", "description": "起始时间，如 2026-10-01 或 -7d"},
                "until": {"type": "string", "description": "结束时间，缺省为现在"},
                "keyword": {"type": "string", "description": "内容过滤关键词"},
                "source_type": {"type": "string",
                                "enum": ["app", "website", "media", "forum", "social"]},
                "match_mode": {"type": "string", "enum": ["substring", "regex", "fuzzy"],
                               "default": "substring"},
                "db_path": {"type": "string", "default": "data/monitor.db"},
                "render_text": {"type": "boolean", "default": False},
            },
            "required": [],
        },
    },
    "diff_runs_summary": {
        "func": diff_runs_summary,
        "description": "对比两次 run 的差异：变化类型计数 + 明细（banner/产品/新闻/帖子）",
        "input_schema": {
            "type": "object",
            "properties": {
                "base_run_id": {"type": "integer"},
                "new_run_id": {"type": "integer"},
                "db_path": {"type": "string", "default": "data/monitor.db"},
                "limit": {"type": "integer", "default": 30},
            },
            "required": ["base_run_id", "new_run_id"],
        },
    },
    "app_trend": {
        "func": app_trend,
        "description": "单个数据源最近 N 次 run 的帧数/产品数/主题趋势序列",
        "input_schema": {
            "type": "object",
            "properties": {
                "app_key": {"type": "string"},
                "db_path": {"type": "string", "default": "data/monitor.db"},
                "n_runs": {"type": "integer", "default": 5},
            },
            "required": ["app_key"],
        },
    },
    "competitor_trend": {
        "func": competitor_trend,
        "description": "逐 run 复算各源四维广告强度分，给出升榜/降榜（同类别竞品多期趋势）",
        "input_schema": {
            "type": "object",
            "properties": {
                "app_keys": {"type": "array", "items": {"type": "string"}},
                "db_path": {"type": "string", "default": "data/monitor.db"},
                "max_runs": {"type": "integer", "default": 8},
            },
            "required": [],
        },
    },
}


# ============================================================
# Tool 路由（按 MCP 协议）
# ============================================================
def call_tool(name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """统一工具调用入口（MCP tool call 接口）。

    Args:
        name: 工具名（必须在 TOOLS_REGISTRY 中）
        arguments: 工具参数 dict

    Returns:
        工具返回 dict（结构化响应）

    stdio 模式下 stdout 是 JSON-RPC 帧通道，任何被调模块里漏出的 print
    都会撕坏帧。所有工具调用都在这层把 stdout 改道到 stderr，形成单一护栏。
    """
    import contextlib
    if name not in TOOLS_REGISTRY:
        return _err("UNKNOWN_TOOL", f"未知工具: {name}", available=list(TOOLS_REGISTRY.keys()))
    func = TOOLS_REGISTRY[name]["func"]
    try:
        with contextlib.redirect_stdout(sys.stderr):
            return func(**arguments)
    except TypeError as e:
        return _err("BAD_ARGS", str(e), tool=name)
    except Exception as e:
        return _err("TOOL_FAILED", str(e), tool=name)


def list_tools() -> Dict[str, Any]:
    """列出全部可用工具（含 schema）。"""
    return {
        "tools": [
            {"name": name, "description": meta["description"],
             "input_schema": meta["input_schema"]}
            for name, meta in TOOLS_REGISTRY.items()
        ]
    }


# ============================================================
# HTTP 服务器（无需 MCP SDK 也能跑）
# ============================================================
def run_http_server(host: str = "127.0.0.1", port: int = 8765):
    """启动 HTTP JSON-RPC 风格服务（兼容 MCP JSON-RPC 协议子集）。

    端点：
    - POST /tools/list → list_tools()
    - POST /tools/call → call_tool(name, arguments)
    - GET /health → {_ok: True, status: "ok", tools: N}
    """
    try:
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    except ImportError:
        print("❌ 无法启动 HTTP 服务器")
        return

    class MCPHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass  # 静默日志

        def _send(self, code, body):
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self._send(200, json.dumps({
                    "ok": True, "status": "running",
                    "tools": len(TOOLS_REGISTRY),
                    "server": SERVER_NAME, "version": SERVER_VERSION,
                    "protocol": MCP_PROTOCOL_VERSION,
                }).encode())
            elif self.path == "/tools/list":
                self._send(200, json.dumps(list_tools()).encode())
            else:
                self._send(404, json.dumps({"ok": False, "error": "not_found"}).encode())

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length)) if length else {}
            except Exception as e:
                self._send(400, json.dumps({"ok": False, "error": str(e)}).encode())
                return

            if self.path == "/tools/call":
                name = payload.get("name", "")
                arguments = payload.get("arguments", {})
                result = call_tool(name, arguments)
                status = 200 if result.get("ok") else 400
                self._send(status, json.dumps(result).encode())
            elif self.path == "/tools/list":
                self._send(200, json.dumps(list_tools()).encode())
            else:
                self._send(404, json.dumps({"ok": False, "error": "not_found"}).encode())

    print(f"🚀 app-home-monitor MCP HTTP server → http://{host}:{port}")
    print(f"   GET  /health           → 健康检查")
    print(f"   GET  /tools/list       → 列出 {len(TOOLS_REGISTRY)} 个工具")
    print(f"   POST /tools/call       → 调用工具（JSON-RPC 风格）")
    print(f"   Ctrl+C 停止")
    server = ThreadingHTTPServer((host, port), MCPHandler)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n👋 退出")
        server.server_close()


# ============================================================
# MCP SDK 启动（如果安装了 anthropic-mcp）
# ============================================================
def run_mcp_stdio():
    """启动 stdio 服务器。

    优先用官方 MCP SDK（pip install mcp）；缺 SDK 时**不再是直接退出**，
    改跑内置的纯标准库行分隔 JSON-RPC 实现（v10.8），stdio 因此零依赖可用。
    """
    try:
        from mcp.server import Server
        from mcp.server.stdio import stdio_server
        from mcp.types import Tool, TextContent
    except ImportError:
        print("ℹ️ 未安装 mcp SDK，使用内置纯标准库 stdio 实现"
              "（如需 SDK 语义请 pip install mcp）", file=sys.stderr, flush=True)
        run_stdio_fallback()
        return

    server = Server(SERVER_NAME)

    @server.list_tools()
    async def handle_list_tools():
        tools_meta = list_tools()["tools"]
        return [
            Tool(
                name=t["name"],
                description=t["description"],
                inputSchema=t["input_schema"],
            )
            for t in tools_meta
        ]

    @server.call_tool()
    async def handle_call_tool(name: str, arguments: dict):
        result = call_tool(name, arguments or {})
        return [TextContent(
            type="text",
            text=json.dumps(result, ensure_ascii=False),
        )]

    import asyncio
    async def main():
        async with stdio_server() as (read_stream, write_stream):
            await server.run(read_stream, write_stream,
                             server.create_initialization_options())

    asyncio.run(main())


# ============================================================
# 纯标准库 stdio 实现（行分隔 JSON-RPC 2.0，MCP 协议子集）
# ============================================================
SERVER_NAME = "app-home-monitor"
SERVER_VERSION = "11.0.0"
MCP_PROTOCOL_VERSION = "2024-11-05"


def _write_frame(payload: Dict[str, Any]) -> None:
    """写一帧到 stdout（本模块内唯一允许直接写 stdout 的地方）"""
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _respond(rid: Any, result: Dict[str, Any]) -> None:
    if rid is None:              # notification：无 id，不能回响应
        return
    _write_frame({"jsonrpc": "2.0", "id": rid, "result": result})


def _respond_error(rid: Any, code: int, message: str) -> None:
    if rid is None:
        return
    _write_frame({"jsonrpc": "2.0", "id": rid,
                  "error": {"code": code, "message": message}})


def handle_stdio_request(req: Dict[str, Any]) -> None:
    """处理一条 JSON-RPC 请求（拆出来便于单测，不必真走 stdin）"""
    method = req.get("method")
    rid = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        client_version = params.get("protocolVersion") or MCP_PROTOCOL_VERSION
        _respond(rid, {
            "protocolVersion": client_version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
        return
    if method in ("notifications/initialized", "initialized"):
        return                                  # notification，无响应
    if method == "ping":
        _respond(rid, {})
        return
    if method == "tools/list":
        _respond(rid, {"tools": [
            {"name": t["name"], "description": t["description"],
             "inputSchema": t["input_schema"]}
            for t in list_tools()["tools"]
        ]})
        return
    if method == "tools/call":
        name = params.get("name", "")
        result = call_tool(name, params.get("arguments") or {})
        _respond(rid, {
            "content": [{"type": "text",
                         "text": json.dumps(result, ensure_ascii=False)}],
            "isError": not result.get("ok", False),
        })
        return
    if method in ("resources/list", "resources/templates/list", "prompts/list"):
        key = {"resources/list": "resources", "prompts/list": "prompts",
               "resources/templates/list": "resourceTemplates"}[method]
        _respond(rid, {key: []})
        return
    _respond_error(rid, -32601, f"Method not found: {method}")


def run_stdio_fallback() -> None:
    """行分隔 JSON-RPC 循环：stdin 读请求，stdout 写响应，日志一律走 stderr。"""
    print(f"ℹ️ {SERVER_NAME} MCP stdio server v{SERVER_VERSION}"
          f"（{len(TOOLS_REGISTRY)} 工具，纯标准库实现）", file=sys.stderr, flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            _respond_error(None, -32700, "Parse error")
            continue
        if not isinstance(req, dict):
            _respond_error(None, -32600, "Invalid Request: 非对象")
            continue
        try:
            handle_stdio_request(req)
        except Exception as e:                       # 单条请求崩不能带走整个服务
            _respond_error(req.get("id"), -32603, f"Internal error: {e}")


# ============================================================
# CLI 入口
# ============================================================
def main():
    parser = argparse.ArgumentParser(
        description=f"app-home-monitor MCP Server v{SERVER_VERSION}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--transport", type=str, default="http",
                        choices=["stdio", "http"],
                        help="传输方式：http (默认，JSON-RPC over HTTP) / "
                             "stdio (行分隔 JSON-RPC；装了 mcp SDK 则用 SDK)")
    parser.add_argument("--host", type=str, default="127.0.0.1",
                        help="HTTP 模式监听地址")
    parser.add_argument("--port", type=int, default=8765,
                        help="HTTP 模式监听端口")
    parser.add_argument("--test", action="store_true",
                        help="自检：列出全部工具并调用 1-2 个测试")
    args = parser.parse_args()

    if args.test:
        # 自检模式：列出全部工具 + 试调几个
        print(f"\n🔧 app-home-monitor MCP Server 自检")
        print(f"=" * 60)
        meta = list_tools()
        print(f"\n工具数: {len(meta['tools'])}")
        for t in meta["tools"]:
            print(f"  - {t['name']}: {t['description']}")
        # 试调
        print(f"\n测试 list_sources(limit=5):")
        print(json.dumps(call_tool("list_sources", {"limit": 5}), ensure_ascii=False, indent=2)[:500])
        print(f"\n测试 check_env():")
        result = call_tool("check_env", {})
        env_ok = result.get("env_ready")
        print(f"  env_ready: {env_ok}")
        return

    if args.transport == "stdio":
        run_mcp_stdio()
    else:
        run_http_server(host=args.host, port=args.port)


if __name__ == "__main__":
    main()