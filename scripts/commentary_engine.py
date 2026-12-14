# -*- coding: utf-8 -*-
"""
commentary_engine.py - 自动点评引擎（统计型 + 趋势型 + 预留 LLM 接口）

三种点评来源：
1. 统计型（statistical）：纯本地统计，无外部依赖
   - ① 同类别横向对比（同类别 APP 推广热点关键词分布）
   - ② OCR 关键词聚类（新人理财/信用卡/基金等）
   - ③ 推荐产品类型分布
2. 趋势型（trend）：基于 storage 中的 diff 数据
   - ① 新增/消失的轮播帧 / 产品的归纳
3. LLM 点评（llm）：调用视觉模型对整页出"一句话点评"
   - 未配 VISION_API_KEY 自动降级；不在主流程中默认开启

设计原则：
- 评论必须客观、可追溯（不编造数字）
- 缺失数据时降级为"暂无"，不乱填
- 三个来源独立可调用，便于 Word 报告分块插入
"""

from __future__ import annotations
import os
import re
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

# ============================================================
# 关键词词典（用于 OCR / 模块文本聚类）
# ============================================================

# 推广热点关键词
HOTSALES_KEYWORDS = {
    "新人理财": ["新人", "新户", "首购", "首投", "新客", "0元", "1元起", "体验金"],
    "稳健理财": ["稳健", "保本", "稳享", "稳利", "添利", "低风险", "中低风险"],
    "基金定投": ["定投", "智能投顾", "投顾", "FOF", "组合"],
    "信用卡": ["信用卡", "白金卡", "钻石卡", "百夫长", "开卡", "刷卡金"],
    "贷款": ["贷", "e贷", "信用贷", "消费贷", "房抵贷", "网捷贷", "借钱"],
    "保险": ["保险", "年金", "寿险", "重疾", "健康险", "意外险"],
    "贵金属": ["黄金", "白银", "积存金", "熊猫金币", "实物金", "账户金"],
    "存款": ["大额存单", "结构性存款", "礼仪存单", "存款"],
    "节日营销": ["春节", "元宵", "端午", "中秋", "国庆", "双11", "618", "开门红", "年末"],
    "季报/年报": ["季报", "年报", "中报", "业绩", "财报"],
}

# 产品类型关键词（与 scraper.PRODUCT_TYPE_KEYWORDS 对齐）
PRODUCT_TYPE_KEYWORDS = {
    "基金": ["基金", "混合", "股票型", "债券型", "指数", "ETF", "联接", "定投"],
    "保险": ["保险", "年金", "寿险", "健康险", "意外险", "重疾"],
    "理财": ["理财", "稳享", "添利", "财富", "计划", "专属理财", "净值型"],
    "贷款": ["贷", "e贷", "信用贷", "消费贷", "房抵贷", "网捷贷"],
    "信用卡": ["信用卡", "白金卡", "钻石卡", "百夫长"],
    "贵金属": ["金", "积存", "熊猫金币", "实物金", "账户外汇", "外汇"],
    "存款": ["存单", "存额", "大额存单", "结构性存款", "礼仪存单"],
}


# ============================================================
# 1. 统计型点评
# ============================================================

def _safe_text(s) -> str:
    """安全取文本（None → ''）"""
    return (s or "").strip()


def _count_keyword_hits(text: str, keywords: List[str]) -> int:
    """统计一个文本里命中多少关键词"""
    t = text.lower()
    return sum(1 for kw in keywords if kw.lower() in t)


def _classify_text_by_keywords(text: str) -> Optional[str]:
    """根据文本命中的关键词返回推广主题"""
    text = text or ""
    hits = []
    for theme, keywords in HOTSALES_KEYWORDS.items():
        n = _count_keyword_hits(text, keywords)
        if n > 0:
            hits.append((theme, n))
    hits.sort(key=lambda x: x[1], reverse=True)
    return hits[0][0] if hits else None


def _classify_product_by_keywords(text: str) -> str:
    """根据文本识别产品类型（与 scraper.detect_product_type 语义一致）"""
    for ptype, keywords in PRODUCT_TYPE_KEYWORDS.items():
        if any(kw in (text or "") for kw in keywords):
            return ptype
    return "其他"


def statistical_summary(results) -> Dict[str, any]:
    """统计型点评主入口

    Args:
        results: ScrapeResult 列表

    Returns:
        {
          "total_apps": int,
          "total_products": int,
          "total_frames": int,
          "category_distribution": {cat: count},
          "hotsales_distribution": {theme: count},    # 推广热点
          "product_type_distribution": {ptype: count},  # 产品类型
          "category_comparison": {cat: {theme: count}},  # 同类别推广对比
          "highlights": List[str],                    # 人话要点
        }
    """
    total_apps = len(results)
    total_products = sum(len(r.products) for r in results)
    total_frames = sum(len(r.carousel_frames) for r in results)

    # 按类别分组
    cat_results: Dict[str, list] = defaultdict(list)
    for r in results:
        cat_results[r.category].append(r)

    # 产品类型分布
    product_types: Counter = Counter()
    for r in results:
        for p in r.products:
            product_types[_classify_product_by_keywords(_safe_text(p.name))] += 1

    # 推广热点（OCR 文案 + 推荐产品名 + 模块 label 都计入）
    hotsales: Counter = Counter()
    cat_comparison: Dict[str, Counter] = defaultdict(Counter)

    for r in results:
        # 1) OCR 文案
        for f in r.carousel_frames:
            slogan = _safe_text(f.ocr_text)
            if not slogan:
                # 退化到视觉模型结果
                if f.vision_result and f.vision_result.get("ad_slogan"):
                    slogan = f.vision_result["ad_slogan"]
            theme = _classify_text_by_keywords(slogan)
            if theme:
                hotsales[theme] += 1
                cat_comparison[r.category][theme] += 1
            # 视觉模型产品类型（比关键词猜测更结构化，应直接计入分布）
            # BUG FIX(v7.5-6): 曾写成 `if ptype and ptype != "其他": pass`，
            # 注释说"已经在 hotsales 里覆盖"，但 hotsales 统计的是推广主题、
            # product_types 统计的是产品类型，两者不是一回事 —— 开了 --with-vision
            # 后视觉模型识别出的产品类型被整个丢弃，产品类型分布只反映关键词分类。
            if f.vision_result:
                ptype = _safe_text(f.vision_result.get("product_type"))
                if ptype and ptype != "其他":
                    product_types[ptype] += 1

        # 2) 推荐产品名
        for p in r.products:
            theme = _classify_text_by_keywords(_safe_text(p.name))
            if theme:
                hotsales[theme] += 1
                cat_comparison[r.category][theme] += 1

        # 3) 页面模块文本（顶部导航 / 卡片标题 / 入口）
        for m in getattr(r, "page_modules", []) or []:
            theme = _classify_text_by_keywords(_safe_text(getattr(m, "label", "")))
            if theme:
                hotsales[theme] += 1
                cat_comparison[r.category][theme] += 1

    # 生成人话要点
    highlights = _build_statistical_highlights(
        total_apps, total_products, total_frames,
        product_types, hotsales, cat_results, results,
    )

    return {
        "total_apps": total_apps,
        "total_products": total_products,
        "total_frames": total_frames,
        "category_distribution": {cat: len(rs) for cat, rs in cat_results.items()},
        "hotsales_distribution": dict(hotsales),
        "product_type_distribution": dict(product_types),
        "category_comparison": {
            cat: dict(counter) for cat, counter in cat_comparison.items()
        },
        "highlights": highlights,
    }


def _build_statistical_highlights(total_apps, total_products, total_frames,
                                   product_types, hotsales, cat_results,
                                   results=()) -> List[str]:
    """从统计数据生成 3-6 条人话要点"""
    lines = []

    if total_apps == 0:
        return ["（本次未采集到任何 APP 数据）"]

    lines.append(f"本次共覆盖 {total_apps} 家金融 APP，"
                 f"采集 {total_products} 个推荐产品、{total_frames} 帧轮播广告图。")

    # 推广热点 TOP 3
    if hotsales:
        top3 = hotsales.most_common(3)
        top_str = "、".join(f"{theme} ({cnt} 次)" for theme, cnt in top3)
        lines.append(f"推广热点 TOP3：{top_str}。")

    # 产品类型分布（基金占比往往最高）
    if product_types:
        total_p = sum(product_types.values())
        if total_p > 0:
            # 找出最高占比
            top_type, top_cnt = product_types.most_common(1)[0]
            # v10.3: 整数除法截断改四舍五入（此前 1/3 显示 33% 而非 33%）
            pct = round(top_cnt * 100 / total_p, 1)
            lines.append(f"推荐产品以「{top_type}」为主，占比约 {pct}%。")

    # 同类别横向对比（找出数据齐全的两类对比）
    if len(cat_results) >= 2:
        # 选择两个数据最多的类别做对比
        sorted_cats = sorted(cat_results.items(), key=lambda x: len(x[1]), reverse=True)
        cat_a, cat_results_a = sorted_cats[0]
        cat_b, cat_results_b = sorted_cats[1]
        if len(cat_results_a) >= 2 and len(cat_results_b) >= 2:
            # 各自 TOP 推广主题
            cat_a_top = Counter()
            cat_b_top = Counter()
            for r in cat_results_a:
                for f in r.carousel_frames:
                    theme = _classify_text_by_keywords(_safe_text(f.ocr_text))
                    if theme:
                        cat_a_top[theme] += 1
            for r in cat_results_b:
                for f in r.carousel_frames:
                    theme = _classify_text_by_keywords(_safe_text(f.ocr_text))
                    if theme:
                        cat_b_top[theme] += 1
            if cat_a_top or cat_b_top:
                a_str = cat_a_top.most_common(1)[0][0] if cat_a_top else "暂无"
                b_str = cat_b_top.most_common(1)[0][0] if cat_b_top else "暂无"
                lines.append(f"横向对比：「{cat_a}」最聚焦「{a_str}」，"
                             f"「{cat_b}」最聚焦「{b_str}」。")

    # 数据完整度（成功数 / 总数）
    # BUG FIX(v7.5-7): 曾写成 cat_results.get("__all__", [])，但 cat_results 的 key
    # 全部来自 r.category（"基金销售"/"国有大行"…），字面量 "__all__" 永不存在，
    # 判断恒 False → success_count 恒为 0 → 立刻被兜底改写成 total_apps，
    # 等于把 r.success 整个丢掉，任何失败都不会体现。现直接从 results 统计。
    success_count = sum(1 for r in results if getattr(r, "success", False))
    failed_count = total_apps - success_count
    if failed_count > 0:
        lines.append(f"数据完整度：{total_apps} 家中 {success_count} 家采集成功、"
                     f"{failed_count} 家失败或降级，解读时请注意样本缺口。")

    return lines


# ============================================================
# 2. 趋势型点评
# ============================================================

def trend_summary(diffs) -> Dict[str, any]:
    """趋势型点评主入口

    Args:
        diffs: DiffItem 列表（来自 diff_engine）

    Returns:
        {
          "total_changes": int,
          "by_change_type": {type: count},
          "hottest_app": str or None,        # 变化最多的 APP
          "highlights": List[str],
        }
    """
    if not diffs:
        return {
            "total_changes": 0,
            "by_change_type": {},
            "hottest_app": None,
            "highlights": ["（首次采集或无 diff 数据，暂无趋势点评）"],
        }

    by_type: Counter = Counter()
    by_app: Counter = Counter()
    for d in diffs:
        by_type[d.change_type] += 1
        by_app[d.app_name or d.app_key] += 1

    highlights = []
    total = len(diffs)
    highlights.append(f"本次共发现 {total} 项变化。")

    # 变化最多的 APP
    if by_app:
        hottest, hot_cnt = by_app.most_common(1)[0]
        highlights.append(f"变化最频繁的 APP：{hottest}（{hot_cnt} 项）。")

    # 各类变化归纳
    # v7.5：中文名从 diff_engine.CHANGE_TYPE_CN 单一真源取
    # （此前三处各存一份，新增 diff 类型必漏改，报告里会吐英文 key）
    try:
        from diff_engine import CHANGE_TYPE_CN as type_names
    except ImportError:
        type_names = {}
    if by_type:
        type_strs = "、".join(
            f"{type_names.get(t, t)} {cnt} 项"
            for t, cnt in by_type.most_common()
        )
        highlights.append(f"分类汇总：{type_strs}。")

    # 营销节奏判断
    added_frames = by_type.get("frame_added", 0)
    text_changes = by_type.get("text_changed", 0)
    if text_changes > 0 and added_frames == 0:
        highlights.append("特征：只换广告语、未换素材 → 营销活动延续更新。")
    elif added_frames > 0 and text_changes > 0:
        highlights.append("特征：素材与广告语同步变化 → 进入新营销周期。")
    elif added_frames > 0 and text_changes == 0:
        highlights.append("特征：只新增素材 → 推广矩阵扩容。")

    return {
        "total_changes": total,
        "by_change_type": dict(by_type),
        "hottest_app": by_app.most_common(1)[0][0] if by_app else None,
        "highlights": highlights,
    }


# ============================================================
# 3. 预留 LLM 接口（默认不调用）
# ============================================================

def llm_summary_available() -> bool:
    """是否启用 LLM 点评（用户配置 VISION_API_KEY + 显式 --with-llm-comment）"""
    return bool(os.environ.get("VISION_API_KEY", "").strip())


# v10: 整页点评专用 prompt（四段式结构化输出，替代此前复用 banner prompt 的占位实现）
FULLPAGE_PROMPT = """请分析这张金融 APP 首页整页截图，输出营销与投放洞察，仅返回 JSON：
{
  "layout": "页面布局概要（顶部轮播区/推荐位/模块分布）",
  "main_products": "主推产品/服务（列出 2-4 个，如'稳健理财''信用卡'）",
  "marketing_strategy": "营销策略点评（主推卖点、促销手段、目标客群）",
  "risk_hints": "风险提示（如有明显夸大收益/保本承诺等表述）"
}
只返回 JSON。无法识别的字段填空字符串。"""


def llm_summary_for_app(app_key: str, screenshot_path: str = "",
                        context_text: str = "") -> List[str]:
    """对单个 APP 的整页出 LLM 结构化点评（v10: 专用整页 prompt）

    Args:
        app_key: APP key
        screenshot_path: 整页截图路径（可选）
        context_text: v10 上下文补充（如 hotsales 主题、diff 变化摘要），
                      帮助模型生成更贴合投放数据的点评

    Returns:
        List[str]：点评列表；缺失依赖时返回 ["（LLM 点评未启用，需 VISION_API_KEY）"]
    """
    if not llm_summary_available():
        return ["（LLM 点评未启用，需配置 VISION_API_KEY）"]

    if not screenshot_path or not os.path.exists(screenshot_path):
        return [f"（{app_key} 无整页截图，跳过 LLM 点评）"]

    try:
        from openai import OpenAI
        import json
        api_key = os.environ.get("VISION_API_KEY", "").strip()
        base_url = os.environ.get("VISION_API_BASE", "https://open.bigmodel.cn/api/paas/v4")
        model = os.environ.get("VISION_MODEL", "glm-4v")

        # 图片压缩为 base64（复用 vision_verify._prepare_image）
        from vision_verify import _prepare_image
        data_uri = _prepare_image(screenshot_path)

        client = OpenAI(api_key=api_key, base_url=base_url)
        user_content = [
            {"type": "image_url", "image_url": {"url": data_uri}},
            {"type": "text",
             "text": FULLPAGE_PROMPT
                     + (f"\n\n补充数据（本次采集）：{context_text[:500]}" if context_text else "")},
        ]
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": user_content}],
            temperature=0.2,
            max_tokens=900,
        )
        content = (resp.choices[0].message.content or "").strip()
        if "```json" in content:
            content = content.split("```json")[1].split("```")[0].strip()
        elif "```" in content:
            content = content.split("```")[1].split("```")[0].strip()
        parsed = json.loads(content)

        lines = []
        if parsed.get("main_products"):
            lines.append(f"主推产品：{parsed['main_products']}")
        if parsed.get("layout"):
            lines.append(f"页面布局：{parsed['layout']}")
        if parsed.get("marketing_strategy"):
            lines.append(f"营销策略：{parsed['marketing_strategy']}")
        if parsed.get("risk_hints"):
            lines.append(f"风险提示：{parsed['risk_hints']}")
        if lines:
            return lines
        return [f"（{app_key} LLM 点评为空）"]
    except Exception as e:
        return [f"（{app_key} LLM 点评异常：{str(e)[:50]}）"]


# ============================================================
# 4. 综合点评（Word 报告用）
# ============================================================

def generate_full_commentary(results, diffs=None, with_llm: bool = False) -> Dict[str, any]:
    """生成 Word 报告用综合点评

    Args:
        results: ScrapeResult 列表
        diffs: DiffItem 列表（可选）
        with_llm: 是否启用 LLM 点评（默认 False）

    Returns:
        {
          "statistical": {统计型点评},
          "trend": {趋势型点评},
          "llm": {app_key: List[str]} (仅 with_llm=True 且可用时),
          "highlights": List[str]  # 合并的人话要点
        }
    """
    stat = statistical_summary(results)
    trend = trend_summary(diffs or [])

    llm_per_app: Dict[str, List[str]] = {}
    if with_llm and llm_summary_available():
        for r in results:
            if r.screenshot_path and os.path.exists(r.screenshot_path):
                llm_per_app[r.app_key] = llm_summary_for_app(r.app_key, r.screenshot_path)

    # 合并要点
    merged = []
    merged.extend(stat.get("highlights", []))
    merged.extend(trend.get("highlights", []))

    # ===== v8 多数据源分析 =====
    cross = cross_source_summary(results, diffs)
    opinion = public_opinion_hotspots(results)
    sentiment = sentiment_analysis(results)
    merged.extend(cross.get("highlights", []))
    merged.extend(opinion.get("highlights", []))
    merged.extend(sentiment.get("highlights", []))

    return {
        "statistical": stat,
        "trend": trend,
        "llm": llm_per_app,
        "cross_source": cross,
        "opinion": opinion,
        "sentiment": sentiment,
        "highlights": merged,
    }


# ============================================================
# 5. v8 多数据源分析
# ============================================================

# 情感词典：从 text_analysis.py 单一真源导入，避免两份漂移
from text_analysis import SENTIMENT_POS as _SENTIMENT_POS, SENTIMENT_NEG as _SENTIMENT_NEG


def _lexicon_sentiment(text: str) -> str:
    """词典级情感判断：positive / negative / neutral"""
    t = text or ""
    pos = sum(1 for kw in _SENTIMENT_POS if kw in t)
    neg = sum(1 for kw in _SENTIMENT_NEG if kw in t)
    if pos > neg:
        return "positive"
    if neg > pos:
        return "negative"
    return "neutral"


def _ad_volume(result) -> int:
    """单数据源的广告投放量代理（轮播帧 + 文字广告 + 视频）"""
    return (len(getattr(result, "carousel_frames", []) or [])
            + len(getattr(result, "text_ads", []) or [])
            + len(getattr(result, "videos", []) or []))


def cross_source_summary(results, diffs=None) -> Dict[str, any]:
    """跨源横向对比：公司维度 vs 平台维度

    投放量代理（拿不到真实预算）：
      company_dimension: 各机构聚合广告量（frame+text_ad+video）+ 新闻量
      platform_dimension: 各 source_type 聚合活跃度
      ad_spend_proxy: 投放量排行
    """
    company: Counter = Counter()      # 机构 -> (广告量, 新闻量)
    company_ads: Dict[str, int] = defaultdict(int)
    company_news: Dict[str, int] = defaultdict(int)
    platform: Counter = Counter()     # source_type -> 活跃度

    for r in results:
        org = r.app_name or r.app_key
        company_ads[org] += _ad_volume(r)
        company_news[org] += len(getattr(r, "news", []) or [])
        _stype = getattr(r, "source_type", "app")
        platform[_stype] += _ad_volume(r) + len(getattr(r, "news", []) or [])
        platform[_stype] += len(getattr(r, "posts", []) or [])

    highlights = []
    # 广告投放量排行 TOP
    if company_ads:
        top_ads = sorted(company_ads.items(), key=lambda x: x[1], reverse=True)[:5]
        top_str = "、".join(f"{name}({cnt}条)" for name, cnt in top_ads if cnt > 0)
        if top_str:
            highlights.append(f"广告投放量 TOP：{top_str}。")

    # 新闻量排行
    if company_news:
        top_news = sorted(company_news.items(), key=lambda x: x[1], reverse=True)[:3]
        top_news_str = "、".join(f"{name}({cnt}篇)" for name, cnt in top_news if cnt > 0)
        if top_news_str:
            highlights.append(f"新闻曝光量 TOP：{top_news_str}。")

    # 平台维度对比
    if len(platform) >= 2:
        top_platform, top_cnt = platform.most_common(1)[0]
        platform_cn = {"app": "APP首页", "website": "机构官网", "media": "财经媒体",
                       "forum": "财经论坛", "social": "自媒体"}.get(top_platform, top_platform)
        highlights.append(f"投放平台最活跃：{platform_cn}（{top_cnt} 条内容）。")

    return {
        "company_ads": dict(company_ads),
        "company_news": dict(company_news),
        "platform_activity": dict(platform),
        "ad_spend_proxy": sorted(company_ads.items(), key=lambda x: x[1], reverse=True),
        "highlights": highlights,
    }


def public_opinion_hotspots(results) -> Dict[str, any]:
    """舆情热点：帖子关键词聚类 + 热帖榜 + 情感分布（词典级）"""
    posts_all = []
    for r in results:
        for p in getattr(r, "posts", []) or []:
            posts_all.append(p)

    if not posts_all:
        return {
            "total_posts": 0,
            "hot_topics": {},
            "hot_posts": [],
            "highlights": ["（本次无论坛/帖子数据，暂无舆情热点）"],
        }

    # 关键词聚类
    topics: Counter = Counter()
    for p in posts_all:
        text = f"{getattr(p, 'title', '')} {getattr(p, 'content', '')}"
        theme = _classify_text_by_keywords(text)
        if theme:
            topics[theme] += 1

    # 热帖榜（按热度 = reply + view + like）
    hot_posts = sorted(
        posts_all,
        key=lambda p: (getattr(p, "reply_count", 0) or 0) + (getattr(p, "view_count", 0) or 0) + (getattr(p, "like_count", 0) or 0),
        reverse=True,
    )[:10]

    highlights = []
    if topics:
        top3 = topics.most_common(3)
        top_str = "、".join(f"{t}({c}次)" for t, c in top3)
        highlights.append(f"舆情热点 TOP：{top_str}。")
    if hot_posts:
        hottest = hot_posts[0]
        hottest_title = (getattr(hottest, "title", "") or "")[:30]
        highlights.append(f"最热帖子：{hottest_title}")

    return {
        "total_posts": len(posts_all),
        "hot_topics": dict(topics),
        "hot_posts": [
            {
                "title": getattr(p, "title", ""),
                "reply": getattr(p, "reply_count", 0),
                "view": getattr(p, "view_count", 0),
                "like": getattr(p, "like_count", 0),
            } for p in hot_posts
        ],
        "highlights": highlights,
    }


def sentiment_analysis(results) -> Dict[str, any]:
    """情感分析：按机构/平台聚合平均情感 + 强正面/强负面清单（词典级）"""
    # 收集所有带文本的数据（news + posts + 帧广告语）
    items = []  # (org, source_type, text)
    for r in results:
        _stype = getattr(r, "source_type", "app")
        for n in getattr(r, "news", []) or []:
            items.append((r.app_name or r.app_key, _stype,
                          f"{getattr(n, 'title', '')} {getattr(n, 'summary', '')}"))
        for p in getattr(r, "posts", []) or []:
            items.append((r.app_name or r.app_key, _stype,
                          f"{getattr(p, 'title', '')} {getattr(p, 'content', '')}"))
        for f in getattr(r, "carousel_frames", []) or []:
            items.append((r.app_name or r.app_key, _stype,
                          getattr(f, "ocr_text", "")))

    if not items:
        return {
            "org_sentiment": {},
            "platform_sentiment": {},
            "positive_list": [],
            "negative_list": [],
            "highlights": ["（本次无文本数据，暂无情感分析）"],
        }

    org_sent: Dict[str, Counter] = defaultdict(Counter)
    platform_sent: Dict[str, Counter] = defaultdict(Counter)
    pos_list, neg_list = [], []

    for org, stype, text in items:
        s = _lexicon_sentiment(text)
        org_sent[org][s] += 1
        platform_sent[stype][s] += 1
        if s == "positive" and text.strip():
            pos_list.append((org, text[:60]))
        elif s == "negative" and text.strip():
            neg_list.append((org, text[:60]))

    highlights = []
    if org_sent:
        pos_orgs = sorted(org_sent.items(), key=lambda x: x[1].get("positive", 0), reverse=True)[:3]
        pos_str = "、".join(f"{name}({cnt.get('positive',0)}正)" for name, cnt in pos_orgs if cnt.get("positive", 0) > 0)
        if pos_str:
            highlights.append(f"正面声音最多：{pos_str}。")
    if neg_list:
        neg_org = neg_list[0][0]
        highlights.append(f"⚠️ 负面信号：{neg_org}（{len(neg_list)} 条负面文本），建议关注。")

    return {
        "org_sentiment": {k: dict(v) for k, v in org_sent.items()},
        "platform_sentiment": {k: dict(v) for k, v in platform_sent.items()},
        "positive_list": pos_list[:10],
        "negative_list": neg_list[:10],
        "highlights": highlights,
    }


# ============================================================
# 自测
# ============================================================

if __name__ == "__main__":
    print("commentary_engine 自测")
    print("=" * 50)

    # 模拟 3 个 APP 的结果
    from dataclasses import dataclass, field

    @dataclass
    class FakeProduct:
        name: str = ""
        product_type: str = ""

    @dataclass
    class FakeFrame:
        ocr_text: str = ""
        vision_result: Optional[dict] = None

    @dataclass
    class FakeResult:
        app_key: str = ""
        app_name: str = ""
        category: str = ""
        products: List = field(default_factory=list)
        carousel_frames: List = field(default_factory=list)
        page_modules: List = field(default_factory=list)
        screenshot_path: str = ""

    r1 = FakeResult(
        app_key="cmb", app_name="招商银行", category="股份制",
        products=[FakeProduct(name="稳健理财", product_type="理财"),
                  FakeProduct(name="黄金积存", product_type="贵金属")],
        carousel_frames=[FakeFrame(ocr_text="新人理财首投立享 8% 年化"),
                        FakeFrame(ocr_text="信用卡白金卡 开卡礼")],
    )
    r2 = FakeResult(
        app_key="icbc", app_name="工商银行", category="国有大行",
        products=[FakeProduct(name="大额存单 3 年期", product_type="存款")],
        carousel_frames=[FakeFrame(ocr_text="基金定投 智能投顾")],
    )
    r3 = FakeResult(
        app_key="ant_fortune", app_name="蚂蚁财富", category="第三方销售",
        products=[],
        carousel_frames=[],
    )

    summary = generate_full_commentary([r1, r2, r3], diffs=None)
    print(f"\n统计型要点 ({len(summary['statistical']['highlights'])} 条):")
    for h in summary["statistical"]["highlights"]:
        print(f"  • {h}")
    print(f"\n趋势型要点 ({len(summary['trend']['highlights'])} 条):")
    for h in summary["trend"]["highlights"]:
        print(f"  • {h}")
    print(f"\n合并要点 ({len(summary['highlights'])} 条):")
    for h in summary["highlights"]:
        print(f"  • {h}")

    print("\n✅ commentary_engine self-test passed")