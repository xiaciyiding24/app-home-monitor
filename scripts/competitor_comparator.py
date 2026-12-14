#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
competitor_comparator.py - 竞品分析对比模块（v9.1 新增）

提供 5 类对比分析：
1. 同类别 APP 横向对比矩阵（同组内各家投放强度）
2. 推广主题分布对比（同组内各家主题偏好）
3. 产品类型覆盖度对比（同组内各家产品矩阵完整度）
4. 跨平台投放对比（APP vs 官网 vs 媒体 vs 论坛 vs 自媒体）
5. 广告语相似度（Jaccard 系数，同行话术重叠度）

设计原则：
- 纯函数优先，便于单测
- 不依赖外部存储，直接消费 ScrapeResult 列表
- 输出结构化对比报告，可被 Word/JSON 渲染
"""
from __future__ import annotations

import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple, Any

try:
    from commentary_engine import (
        HOTSALES_KEYWORDS,
        PRODUCT_TYPE_KEYWORDS,
        _safe_text,
        _classify_text_by_keywords,
        _classify_product_by_keywords,
    )
except ImportError:
    HOTSALES_KEYWORDS = {}
    PRODUCT_TYPE_KEYWORDS = {}
    def _safe_text(s):
        return (s or "").strip()
    def _classify_text_by_keywords(text):
        return None
    def _classify_product_by_keywords(text):
        return "其他"


# ============================================================================
# 数据类
# ============================================================================


@dataclass
class CompetitorMetric:
    """单个竞品的核心指标。"""
    app_key: str = ""
    app_name: str = ""
    category: str = ""
    source_type: str = ""
    carousel_count: int = 0        # 轮播帧数
    product_count: int = 0         # 推荐产品数
    text_ad_count: int = 0         # 文字广告数
    news_count: int = 0            # 新闻数（v8）
    post_count: int = 0            # 帖子数（v8）
    module_count: int = 0          # 页面模块数
    hotsales: Dict[str, int] = field(default_factory=dict)
    product_types: Dict[str, int] = field(default_factory=dict)
    intensity_score: float = 0.0   # 投放强度分（0-100）

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CategoryComparison:
    """同类别竞品对比报告。"""
    category: str = ""
    member_count: int = 0
    metrics: List[CompetitorMetric] = field(default_factory=list)
    hotsales_top3: List[Tuple[str, int]] = field(default_factory=list)
    product_types_top3: List[Tuple[str, int]] = field(default_factory=list)
    intensity_leader: str = ""      # 投放强度第一的 APP
    highlights: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "category": self.category,
            "member_count": self.member_count,
            "metrics": [m.to_dict() for m in self.metrics],
            "hotsales_top3": self.hotsales_top3,
            "product_types_top3": self.product_types_top3,
            "intensity_leader": self.intensity_leader,
            "highlights": self.highlights,
        }


@dataclass
class PlatformComparison:
    """跨平台投放对比报告。"""
    platform: str = ""            # app / website / media / forum / social
    total_sources: int = 0
    total_items: int = 0
    avg_intensity: float = 0.0
    top_source: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class AdSimilarityReport:
    """广告语相似度报告。"""
    app_a: str = ""
    app_b: str = ""
    jaccard: float = 0.0           # 0-1，越高越相似
    common_phrases: List[str] = field(default_factory=list)
    only_a: List[str] = field(default_factory=list)
    only_b: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# ============================================================================
# 1. 计算单个竞品指标
# ============================================================================


def intensity_score_from_counts(carousel_count: int, product_count: int,
                                text_ad_count: int, module_count: int,
                                unique_frame_keys: int, verified_frames: int,
                                intent_kinds: int) -> float:
    """v10.2: 四维加权强度分的纯函数版（compute_metric 与 DB 版共用同一公式）。

    - 数量维度 40%：帧×5+产品×3+广告×2+模块×1，归一化到 100
    - 素材多样性 20%：unique 素材 / 总帧数
    - 结构化质量 20%：vision 校验帧 / 总帧数
    - 意图覆盖 20%：文字广告意图种类 / 4
    """
    raw = carousel_count * 5 + product_count * 3 + text_ad_count * 2 + module_count * 1
    dim_quantity = min(100.0, raw * 2.0)

    dim_diversity = min(100.0, unique_frame_keys / carousel_count * 100.0) if carousel_count else 0.0
    dim_quality = min(100.0, verified_frames / carousel_count * 100.0) if carousel_count else 0.0
    dim_intent = min(100.0, intent_kinds / 4.0 * 100.0) if text_ad_count else 0.0

    return round(
        0.40 * dim_quantity + 0.20 * dim_diversity
        + 0.20 * dim_quality + 0.20 * dim_intent, 1)


def compute_metric(result) -> CompetitorMetric:
    """从单个 ScrapeResult 计算竞品指标。

    v10 强度分升级为四维加权（原为线性数量堆叠）：
      - 数量维度 40%：帧/产品/文字广告/模块（帧×5+产品×3+广告×2+模块×1，归一化到 100）
      - 素材多样性 20%：去重素材占比（unique 图片 hash / 总帧数，重复素材多则强度打折）
      - 结构化质量 20%：vision 校验过的帧占比（有 vision_slogan = 内容已核实）
      - 意图覆盖 20%：文字广告意图种类覆盖（拉新/促活/留存/挽回 ≥2 类加分）

    v10.2: 公式抽取为 intensity_score_from_counts，供 DB 版 compute_metric_from_counts
    与多期趋势 intensity_trend 复用，保证内存版/DB 版打分一致。

    Args:
        result: ScrapeResult 对象（含 carousel_frames/products/page_modules/text_ads/news/posts 等字段）
    """
    m = CompetitorMetric(
        app_key=getattr(result, "app_key", ""),
        app_name=getattr(result, "app_name", ""),
        category=getattr(result, "category", ""),
        source_type=getattr(result, "source_type", "app"),
    )

    # 计数
    m.carousel_count = len(getattr(result, "carousel_frames", []) or [])
    m.product_count = len(getattr(result, "products", []) or [])
    m.text_ad_count = len(getattr(result, "text_ads", []) or [])
    m.news_count = len(getattr(result, "news", []) or [])
    m.post_count = len(getattr(result, "posts", []) or [])
    m.module_count = len(getattr(result, "page_modules", []) or [])

    # 推广热点（OCR + 产品名 + 模块 label + 文字广告）
    hotsales: Counter = Counter()
    for f in getattr(result, "carousel_frames", []) or []:
        theme = _classify_text_by_keywords(_safe_text(f.ocr_text))
        if theme:
            hotsales[theme] += 1
    for p in getattr(result, "products", []) or []:
        theme = _classify_text_by_keywords(_safe_text(p.name))
        if theme:
            hotsales[theme] += 1
    for mod in getattr(result, "page_modules", []) or []:
        theme = _classify_text_by_keywords(_safe_text(getattr(mod, "label", "")))
        if theme:
            hotsales[theme] += 1
    for ad in getattr(result, "text_ads", []) or []:
        theme = _classify_text_by_keywords(_safe_text(getattr(ad, "ad_text", "")))
        if theme:
            hotsales[theme] += 1
    m.hotsales = dict(hotsales)

    # 产品类型
    ptypes: Counter = Counter()
    for p in getattr(result, "products", []) or []:
        ptype = _classify_product_by_keywords(_safe_text(p.name))
        if ptype and ptype != "其他":
            ptypes[ptype] += 1
    m.product_types = dict(ptypes)

    # ── v10 四维强度分（v10.2 走共享纯函数）──
    frames = getattr(result, "carousel_frames", []) or []
    unique_keys = len({(getattr(f, "image_url", "") or "") or (getattr(f, "image_path", "") or "")
                       for f in frames})
    verified = sum(1 for f in frames
                   if _safe_text((getattr(f, "vision_result", None) or {}).get("ad_slogan", "")))
    ads = getattr(result, "text_ads", []) or []
    intents = {getattr(a, "ad_intent", "") or "" for a in ads}
    intents.discard("")
    intents.discard("其他")

    m.intensity_score = intensity_score_from_counts(
        carousel_count=m.carousel_count,
        product_count=m.product_count,
        text_ad_count=m.text_ad_count,
        module_count=m.module_count,
        unique_frame_keys=unique_keys,
        verified_frames=verified,
        intent_kinds=len(intents),
    )
    return m


def compute_metric_from_counts(app_key: str, app_name: str, category: str,
                               source_type: str, carousel_count: int,
                               product_count: int, text_ad_count: int,
                               module_count: int, unique_frame_keys: int,
                               verified_frames: int, intent_kinds: int) -> CompetitorMetric:
    """v10.2: 从 DB 聚合计数（storage.get_intensity_counts 的行）构建 CompetitorMetric。

    与 compute_metric 使用同一强度公式，供历史 run 的强度复算。
    """
    m = CompetitorMetric(
        app_key=app_key, app_name=app_name or app_key,
        category=category, source_type=source_type or "app",
        carousel_count=carousel_count, product_count=product_count,
        text_ad_count=text_ad_count, module_count=module_count,
    )
    m.intensity_score = intensity_score_from_counts(
        carousel_count, product_count, text_ad_count, module_count,
        unique_frame_keys, verified_frames, intent_kinds)
    return m


def classify_trend(scores: List[float], ratio: float = 0.05) -> str:
    """v10.2: 强度序列趋势分类（上升/下降/平稳/数据不足）。

    首末对比：变化幅度超过 ratio 比例判升/降；0→正值视为上升。
    """
    if len(scores) < 2:
        return "insufficient"
    first, last = scores[0], scores[-1]
    if first == 0:
        return "up" if last > 0 else "flat"
    if last > first * (1 + ratio):
        return "up"
    if last < first * (1 - ratio):
        return "down"
    return "flat"


def intensity_trend(storage, app_keys: Optional[List[str]] = None,
                    max_runs: int = 8) -> dict:
    """v10.2 分析强化 F：广告强度多期趋势（近 N 次 run）。

    从 DB 逐 run 复算各源四维强度分，输出逐源分数序列 + 趋势方向 + 升降榜。

    Args:
        storage: RunStorage 实例
        app_keys: 只看指定源（None = 全部）
        max_runs: 回看 run 数

    Returns:
        {"runs": [{"run_id", "ts"}...（时间升序）],
         "series": {app_key: {"app_name", "scores", "delta", "trend", "trend_cn"}},
         "risers"/"fallers": 按 delta 排序的 app_key 列表}
        无历史数据时 series 为空 dict。
    """
    try:
        run_rows = storage.list_runs(limit=max_runs)
    except Exception:
        run_rows = []
    run_rows = list(reversed(run_rows))  # list_runs 为 ts DESC → 升序
    runs = [{"run_id": r.id, "ts": r.ts} for r in run_rows]

    series: Dict[str, dict] = {}
    for run in runs:
        try:
            counts = storage.get_intensity_counts(run["run_id"])
        except Exception:
            continue
        for row in counts:
            key = row.get("app_key", "")
            if not key or (app_keys and key not in app_keys):
                continue
            m = compute_metric_from_counts(
                app_key=key, app_name=row.get("app_name", key), category="",
                source_type="app",
                carousel_count=row.get("frame_count", 0),
                product_count=row.get("product_count", 0),
                text_ad_count=row.get("text_ad_count", 0),
                module_count=row.get("module_count", 0),
                unique_frame_keys=row.get("unique_hash", 0),
                verified_frames=row.get("verified", 0),
                intent_kinds=row.get("intent_kinds", 0),
            )
            entry = series.setdefault(key, {
                "app_name": m.app_name, "scores": [],
                "delta": 0.0, "trend": "insufficient", "trend_cn": "数据不足",
            })
            entry["scores"].append(m.intensity_score)

    TREND_CN = {"up": "上升", "down": "下降", "flat": "平稳", "insufficient": "数据不足"}
    for entry in series.values():
        scores = entry["scores"]
        entry["delta"] = round(scores[-1] - scores[0], 1) if len(scores) >= 2 else 0.0
        entry["trend"] = classify_trend(scores)
        entry["trend_cn"] = TREND_CN.get(entry["trend"], entry["trend"])

    risers = sorted((k for k, v in series.items() if v["delta"] > 0),
                    key=lambda k: -series[k]["delta"])
    fallers = sorted((k for k, v in series.items() if v["delta"] < 0),
                     key=lambda k: series[k]["delta"])

    return {"runs": runs, "series": series, "risers": risers, "fallers": fallers}


# ============================================================================
# 2. 同类别竞品对比
# ============================================================================


def compare_by_category(results, min_members: int = 2) -> List[CategoryComparison]:
    """按类别分组做横向对比。

    Args:
        results: ScrapeResult 列表
        min_members: 至少 N 个成员才做对比（避免小样本偏差）

    Returns:
        List[CategoryComparison]
    """
    # 按 category 分组
    groups: Dict[str, list] = defaultdict(list)
    for r in results:
        cat = getattr(r, "category", "") or "未知"
        groups[cat].append(r)

    reports: List[CategoryComparison] = []
    for cat, members in groups.items():
        if len(members) < min_members:
            continue
        report = CategoryComparison(category=cat, member_count=len(members))
        # 计算每个成员的指标
        metrics = [compute_metric(m) for m in members]
        report.metrics = metrics

        # 汇总推广主题
        cat_hotsales: Counter = Counter()
        cat_ptypes: Counter = Counter()
        for met in metrics:
            for theme, cnt in met.hotsales.items():
                cat_hotsales[theme] += cnt
            for ptype, cnt in met.product_types.items():
                cat_ptypes[ptype] += cnt
        report.hotsales_top3 = cat_hotsales.most_common(3)
        report.product_types_top3 = cat_ptypes.most_common(3)

        # 投放强度第一
        if metrics:
            leader = max(metrics, key=lambda x: x.intensity_score)
            report.intensity_leader = leader.app_name or leader.app_key

        # 生成要点
        report.highlights = _build_category_highlights(cat, metrics, cat_hotsales)
        reports.append(report)
    # 按成员数降序
    reports.sort(key=lambda r: r.member_count, reverse=True)
    return reports


def _build_category_highlights(category: str, metrics: List[CompetitorMetric],
                                hotsales: Counter) -> List[str]:
    """生成类别对比的人话要点。"""
    lines = []
    if not metrics:
        return lines
    n = len(metrics)
    lines.append(f"类别「{category}」共 {n} 家成员。")

    # 平均强度
    avg_intensity = sum(m.intensity_score for m in metrics) / n
    lines.append(f"平均投放强度 {avg_intensity:.1f}（满分 100）。")

    # 最强 TOP1
    leader = max(metrics, key=lambda x: x.intensity_score)
    lines.append(f"投放强度最高：{leader.app_name or leader.app_key}（{leader.intensity_score:.1f}）。")

    # 主题偏好
    if hotsales:
        top_theme, top_cnt = hotsales.most_common(1)[0]
        lines.append(f"集体最关注「{top_theme}」（共 {top_cnt} 次出现）。")

    # 强度差异
    if len(metrics) >= 2:
        sorted_metrics = sorted(metrics, key=lambda x: x.intensity_score, reverse=True)
        first, last = sorted_metrics[0], sorted_metrics[-1]
        gap = first.intensity_score - last.intensity_score
        if gap > 30:
            lines.append(
                f"强度差距较大：{first.app_name or first.app_key} "
                f"({first.intensity_score:.0f}) vs "
                f"{last.app_name or last.app_key} ({last.intensity_score:.0f})，差 {gap:.0f}。"
            )
    return lines


# ============================================================================
# 3. 跨平台投放对比
# ============================================================================


PLATFORM_LABELS = {
    "app": "APP 首页",
    "website": "机构官网",
    "media": "财经媒体",
    "forum": "财经论坛",
    "social": "自媒体",
}


def compare_by_platform(results) -> List[PlatformComparison]:
    """按 source_type 横向对比各平台投放量。

    Returns: List[PlatformComparison]
    """
    groups: Dict[str, list] = defaultdict(list)
    for r in results:
        st = getattr(r, "source_type", "app") or "app"
        groups[st].append(r)

    reports: List[PlatformComparison] = []
    for platform, members in groups.items():
        rpt = PlatformComparison(platform=platform)
        rpt.total_sources = len(members)
        # 计算每个成员的总投放量
        intensities = []
        total_items = 0
        for m in members:
            metric = compute_metric(m)
            intensities.append(metric.intensity_score)
            # v10: 口径与强度分一致 — 只统计广告类（帧/产品/文字广告/模块），
            # 不再混入 news/posts（此前与强度分口径不一致导致两模块数字对不上）
            total_items += (metric.carousel_count + metric.product_count
                            + metric.text_ad_count + metric.module_count)
        rpt.total_items = total_items
        if intensities:
            rpt.avg_intensity = sum(intensities) / len(intensities)
            leader_idx = intensities.index(max(intensities))
            leader_member = members[leader_idx]
            rpt.top_source = getattr(leader_member, "app_name", "") or getattr(leader_member, "app_key", "")
        reports.append(rpt)

    # 按 total_items 降序
    reports.sort(key=lambda x: x.total_items, reverse=True)
    return reports


def cross_platform_summary(results) -> Dict[str, Any]:
    """跨平台汇总统计（简化版，给 Word 报告用）。

    Returns:
        {
            "platforms": [{"platform", "sources", "items", "avg_intensity", "top_source"}],
            "total_sources": int,
            "total_items": int,
            "top_platform": str,
            "highlights": List[str]
        }
    """
    reports = compare_by_platform(results)
    total_sources = sum(r.total_sources for r in reports)
    total_items = sum(r.total_items for r in reports)
    top_platform = reports[0].platform if reports else ""

    highlights = []
    if reports:
        # 平台 TOP
        top_label = PLATFORM_LABELS.get(reports[0].platform, reports[0].platform)
        highlights.append(
            f"投放量第一的平台是「{top_label}」"
            f"（{reports[0].total_items} 条 / {reports[0].total_sources} 个数据源）。"
        )
        # 平台分布
        n_platforms = len(reports)
        if n_platforms >= 3:
            highlights.append(f"共覆盖 {n_platforms} 类平台：{', '.join(PLATFORM_LABELS.get(r.platform, r.platform) for r in reports[:5])}。")

    return {
        "platforms": [r.to_dict() for r in reports],
        "total_sources": total_sources,
        "total_items": total_items,
        "top_platform": top_platform,
        "highlights": highlights,
    }


# ============================================================================
# 4. 广告语相似度（v10: TF 加权 cosine + 共现短语，替代全文本 bigram Jaccard）
# ============================================================================


def _tokenize_ad_text(text: str, min_len: int = 2) -> set:
    """把广告文本切词成集合（词元：bigram + 关键词命中标记）。"""
    text = _safe_text(text)
    if not text:
        return set()
    tokens = set()
    # 1. 整体 bigram（2 字组合）
    for i in range(len(text) - 1):
        tokens.add(text[i:i + 2])
    # 2. 关键词命中（来自 HOTSALES_KEYWORDS）
    for keywords in HOTSALES_KEYWORDS.values():
        for kw in keywords:
            if kw in text:
                tokens.add(f"kw:{kw}")
    # 3. 过滤短词
    return {t for t in tokens if len(t) >= min_len}


def _tf_vector(text: str) -> Dict[str, float]:
    """v10: 词元 TF 向量（bigram 计数 + 关键词标记加权）。"""
    tokens = _tokenize_ad_text(text)
    vec: Dict[str, float] = {}
    for t in tokens:
        if t.startswith("kw:"):
            # 关键词命中权重 ×3（语义强信号）
            vec[t] = vec.get(t, 0.0) + 3.0
        else:
            vec[t] = vec.get(t, 0.0) + 1.0
    return vec


def _cosine(vec_a: Dict[str, float], vec_b: Dict[str, float]) -> float:
    if not vec_a or not vec_b:
        return 0.0
    dot = sum(v * vec_b.get(k, 0.0) for k, v in vec_a.items())
    norm_a = sum(v * v for v in vec_a.values()) ** 0.5
    norm_b = sum(v * v for v in vec_b.values()) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _extract_common_phrases(text_a: str, text_b: str, max_phrases: int = 10,
                            max_n: int = 4) -> List[str]:
    """v10: 提取两侧文本共同出现的连续 n-gram 短语（2-4 字），替代 raw bigram 碎片。

    过滤单字/纯数字噪声，按长度降序（长短语信息量更高）。
    """
    if not text_a or not text_b:
        return []
    found = set()
    for n in range(max_n, 1, -1):  # 4-gram → 2-gram
        grams_a = {text_a[i:i + n] for i in range(len(text_a) - n + 1)}
        grams_b = {text_b[i:i + n] for i in range(len(text_b) - n + 1)}
        for g in grams_a & grams_b:
            if re.fullmatch(r"[\d\s%]+", g):  # 纯数字噪声
                continue
            found.add(g)
    # 按长度降序 + 去重（短短语包含在长短语中时只留长的）
    ranked = sorted(found, key=lambda s: (-len(s), s))
    return ranked[:max_phrases]


def compute_ad_similarity(text_a: str, text_b: str) -> float:
    """计算两段广告文本的相似度（v10: TF 加权 cosine，0-1）。"""
    if not _safe_text(text_a) or not _safe_text(text_b):
        return 0.0
    return round(_cosine(_tf_vector(text_a), _tf_vector(text_b)), 3)


def compare_ad_similarity(results, top_n: int = 5,
                          min_similarity: float = 0.3,
                          min_jaccard: Optional[float] = None) -> List[AdSimilarityReport]:
    """找出竞品间广告语相似度最高的几对。

    Args:
        results: ScrapeResult 列表
        top_n: 返回 TOP N 对
        min_similarity: 最低相似度阈值（过滤掉噪声对）
        min_jaccard: 兼容旧参数名（v9.1 曾用）；提供时覆盖 min_similarity
    """
    if min_jaccard is not None:
        min_similarity = min_jaccard
    # 收集所有广告文本（含 OCR + 文字广告）
    ad_texts: Dict[str, List[str]] = defaultdict(list)
    for r in results:
        app = getattr(r, "app_name", "") or getattr(r, "app_key", "")
        if not app:
            continue
        for f in getattr(r, "carousel_frames", []) or []:
            t = _safe_text(f.ocr_text)
            if t:
                ad_texts[app].append(t)
        for ad in getattr(r, "text_ads", []) or []:
            t = _safe_text(getattr(ad, "ad_text", ""))
            if t:
                ad_texts[app].append(t)

    apps = list(ad_texts.keys())
    pairs: List[AdSimilarityReport] = []
    for i in range(len(apps)):
        for j in range(i + 1, len(apps)):
            app_a, app_b = apps[i], apps[j]
            texts_a = " ".join(ad_texts[app_a])
            texts_b = " ".join(ad_texts[app_b])
            sim = compute_ad_similarity(texts_a, texts_b)
            if sim >= min_similarity:
                pairs.append(AdSimilarityReport(
                    app_a=app_a, app_b=app_b,
                    jaccard=sim,  # 字段名兼容（语义 = 相似度）
                    common_phrases=_extract_common_phrases(texts_a, texts_b),
                ))
    pairs.sort(key=lambda p: p.jaccard, reverse=True)
    return pairs[:top_n]


# ============================================================================
# 5. 投放强度排行榜（v10: 品类内 z-score 归一化后跨品类排行）
# ============================================================================


def intensity_leaderboard(results, top_n: int = 10) -> List[CompetitorMetric]:
    """跨类别的投放强度排行榜 TOP N。

    v10: 先按品类内 z-score 归一化（消除"国有大行 vs 基金销售"不可比问题），
    再按归一化分跨品类排序。

    Args:
        results: ScrapeResult 列表
        top_n: 返回数量
    """
    metrics = [compute_metric(r) for r in results]
    if not metrics:
        return []
    # 品类内 z-score 归一化
    by_cat: Dict[str, List[CompetitorMetric]] = defaultdict(list)
    for m in metrics:
        by_cat[m.category or "未知"].append(m)
    for cat, members in by_cat.items():
        scores = [m.intensity_score for m in members]
        if len(members) < 2:
            # 单成员类别：归一化分 = 原始分（无法计算标准差）
            for m in members:
                m.intensity_score = round(m.intensity_score, 1)
            continue
        mean = sum(scores) / len(scores)
        std = (sum((s - mean) ** 2 for s in scores) / len(scores)) ** 0.5
        if std == 0:
            for m in members:
                m.intensity_score = round(m.intensity_score, 1)
            continue
        for m in members:
            z = (m.intensity_score - mean) / std
            # 映射到 0-100（z-score 一般 ±3）
            m.intensity_score = round(min(100.0, max(0.0, 50 + z * 16.7)), 1)
    metrics.sort(key=lambda m: m.intensity_score, reverse=True)
    return metrics[:top_n]


# ============================================================================
# 5b. 素材复用检测（v10: 同图多投）
# ============================================================================


def detect_shared_assets(results, min_share: int = 2) -> Dict[str, List[Dict[str, Any]]]:
    """v10: 按图片文件哈希聚类检测"同一张广告图被多家复用"。

    Args:
        results: ScrapeResult 列表
        min_share: 至少多少家复用才报告（默认 2）

    Returns:
        {"<image_hash>": [{"app_name", "frame_index", "image_path", "ocr_text"}, ...], ...}
        仅包含被 ≥min_share 家使用的素材。
    """
    import hashlib
    groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in results:
        app = getattr(r, "app_name", "") or getattr(r, "app_key", "")
        for f in getattr(r, "carousel_frames", []) or []:
            path = getattr(f, "image_path", "") or ""
            if not path or not os.path.isfile(path):
                continue
            try:
                # v10.3 修复:with 管理句柄（此前 open() 未关闭，大量图片时句柄泄漏）
                with open(path, "rb") as fh:
                    h = hashlib.md5(fh.read()).hexdigest()[:32]
            except Exception:
                continue
            groups[h].append({
                "app_name": app,
                "frame_index": getattr(f, "frame_index", 0),
                "image_path": path,
                "ocr_text": _safe_text(getattr(f, "ocr_text", ""))[:60],
            })
    # 只保留被 ≥min_share 家（不同 app）复用的素材
    shared: Dict[str, List[Dict[str, Any]]] = {}
    for h, items in groups.items():
        apps_using = {it["app_name"] for it in items}
        if len(apps_using) >= min_share:
            shared[h] = items
    return shared


# ============================================================================
# 综合报告
# ============================================================================


def full_competitor_report(results) -> Dict[str, Any]:
    """生成完整竞品分析报告（Word 报告用）。

    v10 新增：素材复用检测（同图多投）。

    Returns:
        {
            "by_category": [CategoryComparison.to_dict()],
            "by_platform": [PlatformComparison.to_dict()],
            "similarity_pairs": [AdSimilarityReport.to_dict()],
            "intensity_leaderboard": [CompetitorMetric.to_dict()],
            "shared_assets": {"image_hash": [usage...]},
            "highlights": List[str]
        }
    """
    by_cat = compare_by_category(results, min_members=2)
    by_plat = compare_by_platform(results)
    sim_pairs = compare_ad_similarity(results, top_n=5, min_similarity=0.3)
    leaders = intensity_leaderboard(results, top_n=10)
    shared = detect_shared_assets(results, min_share=2)

    # 汇总要点
    highlights: List[str] = []
    if leaders:
        top = leaders[0]
        highlights.append(
            f"全市场投放强度第一：{top.app_name or top.app_key}（{top.intensity_score:.0f}/100）。"
        )
    if by_cat:
        # 成员数最多的类别
        top_cat = by_cat[0]
        highlights.append(
            f"覆盖成员最多的类别：「{top_cat.category}」（{top_cat.member_count} 家）。"
        )
    if sim_pairs:
        top_sim = sim_pairs[0]
        highlights.append(
            f"广告语相似度最高：{top_sim.app_a} ↔ {top_sim.app_b}（相似度={top_sim.jaccard:.2f}）。"
        )
    if shared:
        top_hash = max(shared, key=lambda h: len({u["app_name"] for u in shared[h]}))
        users = {u["app_name"] for u in shared[top_hash]}
        highlights.append(
            f"素材复用：检测到 {len(shared)} 组广告图被多家复用，"
            f"其中一组被 {len(users)} 家使用（{'、'.join(list(users)[:3])}…）。"
        )

    return {
        "by_category": [r.to_dict() for r in by_cat],
        "by_platform": [r.to_dict() for r in by_plat],
        "similarity_pairs": [p.to_dict() for p in sim_pairs],
        "intensity_leaderboard": [m.to_dict() for m in leaders],
        "shared_assets": shared,
        "highlights": highlights,
    }


if __name__ == "__main__":
    # 自测
    print("competitor_comparator 自测")
    print("compute_ad_similarity('新户专享 立减100', '新人理财 立享100'):",
          compute_ad_similarity("新户专享 立减100", "新人理财 立享100"))
    print("compute_ad_similarity('限时抢购', '稳健理财 年化4%'):",
          compute_ad_similarity("限时抢购", "稳健理财 年化4%"))