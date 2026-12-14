# -*- coding: utf-8 -*-
"""
ad_slot_extractor.py - v11 广告位归一化提取（多来源统一数据整合）

把五类原始素材（轮播帧 / 文字广告 / 视频 / 推荐产品 / 页面入口）统一收敛为
``scraper.AdSlot``：同一 source_key 下按「位类型 + 归一化位置」聚合，产出
跨机构可对齐的 slot_id。这样广告位第一次成为可枚举、可分组、可 diff 的实体，
横向对比只需消费 ScrapeResult.slots，不必再猜 page_position 自由文本。

设计原则：
- 纯函数优先：normalize_position / build_slot_id / build_ad_slots 均可单测，无浏览器依赖
- 零侵入：不改动任何采集器；在 run.py 采集完成后调用 enrich_results() 即可
- 可比性：位类型白名单 + 位置别名映射，避免"顶部轮播区/顶部轮播广告区"被当成两个位
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

from scraper import AdSlot, CarouselFrame, ScrapeResult, TextAd

# ============================================================================
# 位类型与位置归一化（跨机构可比的前提）
# ============================================================================

SLOT_TYPE_CAROUSEL = "carousel"   # 首页轮播位
SLOT_TYPE_BANNER = "banner"       # Banner 位（顶部固定图）
SLOT_TYPE_TEXT = "text"           # 文字广告位
SLOT_TYPE_VIDEO = "video"         # 视频广告位
SLOT_TYPE_PRODUCT = "product"     # 产品推荐位
SLOT_TYPE_ENTRY = "entry"         # 活动入口/导航位
SLOT_TYPE_OTHER = "other"         # 其他/未知位

SLOT_TYPE_CN = {
    SLOT_TYPE_CAROUSEL: "首页轮播位",
    SLOT_TYPE_BANNER: "Banner 位",
    SLOT_TYPE_TEXT: "文字广告位",
    SLOT_TYPE_VIDEO: "视频广告位",
    SLOT_TYPE_PRODUCT: "产品推荐位",
    SLOT_TYPE_ENTRY: "活动入口位",
    SLOT_TYPE_OTHER: "其他广告位",
}
SLOT_TYPE_ORDER = (
    SLOT_TYPE_CAROUSEL, SLOT_TYPE_BANNER, SLOT_TYPE_TEXT,
    SLOT_TYPE_VIDEO, SLOT_TYPE_PRODUCT, SLOT_TYPE_ENTRY, SLOT_TYPE_OTHER,
)

# 位置别名 → 归一化位置（键为小写、去空格后的匹配片段）
_POSITION_ALIASES = (
    (("顶部轮播广告区", "顶部轮播区", "轮播组件区", "banner", "focus", "swiper", "carousel"),
     "顶部轮播位"),
    (("热门推荐区", "首页推荐位", "推荐", "hot", "recommend"), "首页推荐位"),
    (("产品列表区", "产品", "理财", "product"), "产品列表位"),
    (("活动入口", "入口", "导航", "entry", "nav", "tab"), "活动入口位"),
    (("资讯", "公告", "新闻", "news", "notice"), "资讯公告位"),
    (("视频", "video", "player"), "视频位"),
    (("文字", "文案", "text"), "文字广告位"),
    (("侧边", "侧栏", "sidebar"), "侧边广告位"),
    (("底部", "footer", "bottom"), "底部广告位"),
)


def normalize_position(raw: str, slot_type: str = SLOT_TYPE_OTHER) -> str:
    """把自由文本 page_position 映射为跨机构可比的归一化位置。

    未知文本按位类型兜底，保证任何位都能拿到稳定标签（对比时不会出现空列）。
    """
    text = (raw or "").strip().lower()
    if text:
        for keys, label in _POSITION_ALIASES:
            if any(k in text for k in keys):
                return label
    return SLOT_TYPE_CN.get(slot_type, SLOT_TYPE_CN[SLOT_TYPE_OTHER])


def infer_slot_type(raw_position: str, item_kind: str = "") -> str:
    """根据素材种类 + 位置文本判定位类型（素材种类优先）。"""
    kind = (item_kind or "").strip().lower()
    if kind in SLOT_TYPE_CN and kind != SLOT_TYPE_OTHER:
        return kind
    text = (raw_position or "").lower()
    if "视频" in text or "video" in text:
        return SLOT_TYPE_VIDEO
    if "banner" in text or "顶部轮播" in text:
        return SLOT_TYPE_BANNER
    if "文字" in text or "文案" in text or "text" in text:
        return SLOT_TYPE_TEXT
    if "产品" in text or "列表" in text:
        return SLOT_TYPE_PRODUCT
    if "入口" in text or "导航" in text:
        return SLOT_TYPE_ENTRY
    if "轮播" in text or "swiper" in text:
        return SLOT_TYPE_CAROUSEL
    return SLOT_TYPE_OTHER


def build_slot_id(source_key: str, slot_type: str, normalized_position: str,
                  page_index: int = 0) -> str:
    """稳定位 ID：源 | 位类型 | 归一化位置 | 页序号。"""
    return f"{source_key}|{slot_type}|{normalized_position}|{int(page_index or 0)}"


def _sample(text: str, limit: int = 80) -> str:
    return " ".join((text or "").split())[:limit]


# ============================================================================
# 广告强度/意图回填（此前 DB 有列但采集侧从不赋值）
# ============================================================================

def _frame_text(frame: CarouselFrame) -> str:
    """帧的可判定文案：OCR 优先，视觉模型识别文案兜底。"""
    vision = frame.vision_result or {}
    return (frame.ocr_text or "") or (vision.get("ad_slogan") or "")


def enrich_frame(frame: CarouselFrame) -> None:
    """给单个轮播帧回填 ad_score / ad_intent（幂等）。"""
    if not isinstance(frame, CarouselFrame):
        return
    text = _frame_text(frame)
    if not text:
        return
    if not getattr(frame, "ad_score", 0):
        try:
            from ad_fetcher_enhance import extract_ad_score
            frame.ad_score = extract_ad_score(text)
        except Exception:
            frame.ad_score = 0
    if not getattr(frame, "ad_intent", ""):
        try:
            from ad_fetcher_enhance import classify_ad_intent
            intent, hits = classify_ad_intent(text)
            frame.ad_intent = intent if hits else "其他"
        except Exception:
            frame.ad_intent = "其他"


def enrich_text_ad(ad: TextAd) -> None:
    """给文字广告回填缺失的强度/意图（website_collector 已填则不改）。"""
    if not isinstance(ad, TextAd) or not getattr(ad, "ad_text", ""):
        return
    if not getattr(ad, "ad_score", 0):
        try:
            from ad_fetcher_enhance import extract_ad_score
            ad.ad_score = extract_ad_score(ad.ad_text)
        except Exception:
            ad.ad_score = 0
    if not getattr(ad, "ad_intent", ""):
        try:
            from ad_fetcher_enhance import classify_ad_intent
            intent, hits = classify_ad_intent(ad.ad_text)
            ad.ad_intent = intent if hits else "其他"
        except Exception:
            ad.ad_intent = "其他"


def enrich_result(result: ScrapeResult) -> int:
    """回填单个结果的帧/文字广告强度并重建 slots，返回广告位数量。"""
    for frame in getattr(result, "carousel_frames", None) or []:
        enrich_frame(frame)
    for ad in getattr(result, "text_ads", None) or []:
        enrich_text_ad(ad)
    result.slots = build_ad_slots(result)
    return len(result.slots)


def enrich_results(results: Iterable[ScrapeResult]) -> int:
    """批量回填；返回广告位总数。兼容任意可迭代对象。"""
    total = 0
    for result in results or []:
        try:
            total += enrich_result(result)
        except Exception:
            # 单个源结构异常不影响整体，保持后续源可比
            continue
    return total


# ============================================================================
# 广告位聚合
# ============================================================================

def _slot_key(source_key: str, slot_type: str, raw_position: str,
              page_index: int = 0) -> Tuple[str, str, str, int]:
    return (source_key, slot_type,
            normalize_position(raw_position, slot_type), int(page_index or 0))


def build_ad_slots(result: ScrapeResult) -> List[AdSlot]:
    """把一个 ScrapeResult 的五类素材聚合成 AdSlot 列表（纯函数）。

    聚合键：(source_key, slot_type, normalized_position, page_index)。
    同一位上的多帧/多条文字广告合并为一行，保留样本与最大强度分。
    """
    if result is None:
        return []
    buckets: Dict[Tuple[str, str, str, int], AdSlot] = {}
    sk = result.app_key or result.app_name or "unknown"
    sn = result.app_name or sk

    def _bucket(slot_type: str, raw_position: str, page_index: int = 0) -> AdSlot:
        key = _slot_key(sk, slot_type, raw_position, page_index)
        norm = key[2]
        slot = buckets.get(key)
        if slot is None:
            slot = AdSlot(
                slot_id=build_slot_id(sk, slot_type, norm, page_index),
                slot_type=slot_type,
                slot_label=SLOT_TYPE_CN[slot_type],
                source_key=sk, source_name=sn,
                category=getattr(result, "category", "") or "",
                source_type=getattr(result, "source_type", "app") or "app",
                raw_position=(raw_position or "").strip(),
                normalized_position=norm,
                page_index=int(page_index or 0),
            )
            buckets[key] = slot
        return slot

    # 1) 轮播帧 / Banner：按位置归并；banner 与 carousel 依据文本区分
    for frame in getattr(result, "carousel_frames", None) or []:
        raw = getattr(frame, "page_position", "") or ""
        slot_type = SLOT_TYPE_BANNER if "banner" in raw.lower() else SLOT_TYPE_CAROUSEL
        slot = _bucket(slot_type, raw, getattr(frame, "page_index", 0))
        text = _frame_text(frame)
        if text:
            slot.ad_text_samples.append(_sample(text))
        if getattr(frame, "image_path", ""):
            slot.image_paths.append(frame.image_path)
        if getattr(frame, "link_url", ""):
            slot.link_urls.append(frame.link_url)
        slot.ad_score = max(slot.ad_score, int(getattr(frame, "ad_score", 0) or 0))
        intent = getattr(frame, "ad_intent", "") or ""
        if intent and intent != "其他" and slot.ad_intent in ("", "其他"):
            slot.ad_intent = intent
        slot.item_count += 1

    # 2) 文字广告
    for ad in getattr(result, "text_ads", None) or []:
        raw = getattr(ad, "page_position", "") or "文字广告位"
        slot = _bucket(SLOT_TYPE_TEXT, raw)
        if getattr(ad, "ad_text", ""):
            slot.ad_text_samples.append(_sample(ad.ad_text))
        if getattr(ad, "link_url", ""):
            slot.link_urls.append(ad.link_url)
        if getattr(ad, "content_hash", ""):
            slot.content_hashes.append(ad.content_hash)
        slot.ad_score = max(slot.ad_score, int(getattr(ad, "ad_score", 0) or 0))
        intent = getattr(ad, "ad_intent", "") or ""
        if intent and intent != "其他" and slot.ad_intent in ("", "其他"):
            slot.ad_intent = intent
        slot.item_count += 1

    # 3) 视频广告
    for video in getattr(result, "videos", None) or []:
        slot = _bucket(SLOT_TYPE_VIDEO, "视频位")
        video_text = getattr(video, "ocr_combined", "") or getattr(video, "title", "")
        if video_text:
            slot.ad_text_samples.append(_sample(video_text))
        if getattr(video, "poster_path", ""):
            slot.image_paths.append(video.poster_path)
        if getattr(video, "content_hash", ""):
            slot.content_hashes.append(video.content_hash)
        if video_text:
            slot.ad_score = max(slot.ad_score, int(_safe_ad_score(video_text)))
        slot.item_count += 1

    # 4) 产品推荐位
    for product in getattr(result, "products", None) or []:
        raw = getattr(product, "page_position", "") or "产品列表位"
        slot = _bucket(SLOT_TYPE_PRODUCT, raw)
        if getattr(product, "name", ""):
            slot.ad_text_samples.append(_sample(product.name))
        if getattr(product, "detail_url", ""):
            slot.link_urls.append(product.detail_url)
        slot.item_count += 1

    # 5) 页面入口/导航模块
    for module in getattr(result, "page_modules", None) or []:
        kind = getattr(module, "kind", "") or "entry"
        raw = "活动入口位" if kind in ("entry", "tab") else "导航位"
        slot = _bucket(SLOT_TYPE_ENTRY, raw)
        if getattr(module, "label", ""):
            slot.ad_text_samples.append(_sample(module.label))
        if getattr(module, "link_url", ""):
            slot.link_urls.append(module.link_url)
        slot.item_count += 1

    # 位置描述兜底（页面自身描述的位，如"顶部轮播广告区"但无帧素材）
    for pos in getattr(result, "page_positions", None) or []:
        if not isinstance(pos, str) or not pos.strip():
            continue
        slot_type = infer_slot_type(pos)
        _bucket(slot_type, pos)

    slots = list(buckets.values())
    # 稳定排序：位类型顺序 → 位置名，保证跨源/跨 run 的顺序一致可比
    order = {t: i for i, t in enumerate(SLOT_TYPE_ORDER)}
    slots.sort(key=lambda s: (order.get(s.slot_type, 99), s.normalized_position,
                              s.page_index))
    return slots


def _safe_ad_score(text: str) -> int:
    try:
        from ad_fetcher_enhance import extract_ad_score
        return extract_ad_score(text)
    except Exception:
        return 0


def completeness_summary(results: Iterable[ScrapeResult]) -> Dict[str, object]:
    """采集完整性视图：每个源是否有广告位、覆盖哪些位类型、字段缺口。"""
    sources = list(results or [])
    total = len(sources)
    with_slots = 0
    slot_count = 0
    by_type: Dict[str, int] = defaultdict(int)
    no_slot_sources: List[str] = []
    missing_text = 0
    missing_score = 0
    for r in sources:
        slots = getattr(r, "slots", None) or []
        slot_count += len(slots)
        if not slots:
            no_slot_sources.append(r.app_name or r.app_key)
        else:
            with_slots += 1
        for slot in slots:
            by_type[slot.slot_type] += 1
            if not slot.ad_text_samples:
                missing_text += 1
            if not slot.ad_score:
                missing_score += 1
    return {
        "total_sources": total,
        "sources_with_slots": with_slots,
        "coverage_ratio": round(with_slots / total, 3) if total else 0.0,
        "total_slots": slot_count,
        "by_slot_type": {t: by_type.get(t, 0) for t in SLOT_TYPE_ORDER},
        "no_slot_sources": no_slot_sources,
        "slots_without_text": missing_text,
        "slots_without_score": missing_score,
    }


if __name__ == "__main__":
    print("ad_slot_extractor 模块自测")
    print("  位类型:", ", ".join(SLOT_TYPE_CN.values()))
    print("  归一化:", normalize_position("顶部轮播广告区", SLOT_TYPE_CAROUSEL))
