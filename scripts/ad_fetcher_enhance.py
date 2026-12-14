#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ad_fetcher_enhance.py - 广告/公告信息获取增强模块（v9.1 新增）

扩展 carousel_extractor + website_collector + news_collector 的能力：

1. 扩展广告话术关键词（30 → 100+）
2. 新增视频海报帧提取（v8 阶段2 部分实装）
3. 新增背景图 CSS background-image 解析增强
4. 新增"数字热度"综合评分（点赞×1 + 回复×5 + 浏览×0.1）
5. 新增"日期灵活解析"（"3 小时前"/"昨天"/"X 天前"/"刚刚"）

设计原则：
- 纯函数优先，便于单测
- 不破坏现有 API，仅提供新工具函数
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple


# ============================================================================
# 1. 扩展广告话术关键词（30 → 100+）
# ============================================================================

# 扩展后的广告话术关键词（v9.1）
AD_HINT_KEYWORDS_V2 = [
    # ===== 促销类 =====
    "免费", "立减", "限时", "优惠", "特惠", "折扣", "秒杀", "首发", "上新", "热销",
    "爆款", "活动", "抢购", "特卖", "限时抢", "限时特惠", "立享", "立得", "秒到",
    "直降", "满减", "满送", "限时折扣", "限量", "限免", "免息", "0元", "1元起",
    # ===== 拉新类 =====
    "开卡", "新户", "新人", "首购", "首投", "新客", "体验金", "体验", "邀您", "邀请",
    "注册", "开户", "开户礼", "首绑", "首刷", "首次", "专享", "专属", "定制",
    # ===== 福利/权益类 =====
    "好礼", "礼遇", "福利", "红包", "抽奖", "积分", "签到", "任务", "激励",
    "返现", "返利", "返券", "抵扣", "加息", "提息", "加赠", "赠送", "礼品",
    # ===== 收益/业绩类 =====
    "理财", "定存", "预期年化", "业绩比较基准", "收益率", "年化", "最高", "超预期",
    # ===== 行动号召 =====
    "立即", "马上抢", "马上", "立即领取", "立即参与", "立即申请", "立即开户",
    "点击", "了解", "查看", "查看详情", "申请", "认购", "申购", "订阅", "关注",
    # ===== 节日/营销 =====
    "春节", "元宵", "端午", "中秋", "国庆", "双11", "618", "开门红", "年末",
    "情人节", "母亲节", "父亲节", "重阳", "腊八", "新春", "喜庆", "贺岁",
    # ===== 品牌/服务 =====
    "尊享", "私人银行", "私行", "白金", "钻石", "黑卡", "高端", "VIP", "至臻",
    "贴心", "专属服务", "一站式", "定制化", "智能", "数字化",
    # ===== 教育/信任类 =====
    "稳健", "安全", "可靠", "保障", "省心", "放心", "透明", "专业", "权威",
    "合规", "监管", "认证", "国资", "央企", "上市公司",
    # ===== 投资标的 =====
    "基金", "股票", "债券", "ETF", "联接", "指数", "混合", "理财", "存款",
    "大额存单", "结构性", "黄金", "白银", "积存金", "外汇", "期货", "期权",
    "公募", "私募", "FOF", "投顾", "智能投顾",
]


def is_ad_text(text: str, keywords: Optional[List[str]] = None) -> bool:
    """判断文本是否像广告话术（v9.1 扩展版）。

    Args:
        text: 待检测文本
        keywords: 自定义关键词列表（默认使用扩展版 AD_HINT_KEYWORDS_V2）
    """
    kws = keywords or AD_HINT_KEYWORDS_V2
    if not text:
        return False
    text = text.strip()
    if len(text) < 2 or len(text) > 200:
        return False
    return any(kw in text for kw in kws)


def extract_ad_score(text: str, keywords: Optional[List[str]] = None) -> int:
    """计算文本的广告强度分（命中关键词数）。

    用于评估"这段文字有多像广告"。
    """
    kws = keywords or AD_HINT_KEYWORDS_V2
    if not text:
        return 0
    return sum(1 for kw in kws if kw in text)


# ============================================================================
# 2. 视频海报帧提取（v8 阶段2 部分实装）
# ============================================================================

# 视频元素常见选择器（用于提取 poster 属性）
VIDEO_POSTER_SELECTORS = [
    "video[poster]",
    ".video-poster img",
    "[class*='video'] img[src]",
    "[class*='player'] img",
    ".v-cover img",
]

# 视频标题常见选择器
VIDEO_TITLE_SELECTORS = [
    "video + .title",
    ".video-title",
    "[class*='video'] [class*='title']",
    ".v-title",
]


def extract_video_posters_from_html(html: str) -> List[Dict]:
    """从 HTML 字符串提取视频海报信息。

    纯字符串解析，不依赖 Playwright。用于服务端/离线分析。

    Returns: [{"poster_url", "title", "source_tag"}, ...]
    """
    items: List[Dict] = []
    seen = set()

    # 1. video[poster] 属性
    for m in re.finditer(r'<video[^>]*\sposter=["\']([^"\']+)["\'][^>]*>(.*?)</video>',
                          html, re.DOTALL | re.IGNORECASE):
        url = m.group(1).strip()
        if not url or url in seen:
            continue
        seen.add(url)
        # 尝试从内嵌内容找 title
        title_m = re.search(r'<[^>]*title=["\']([^"\']+)["\']', m.group(2))
        title = title_m.group(1) if title_m else ""
        items.append({
            "poster_url": url,
            "title": title,
            "source_tag": "video-poster",
        })

    # 2. video-poster / v-cover 容器
    for m in re.finditer(r'<img[^>]*\s(?:src|data-src)=["\']([^"\']+\.(?:jpg|jpeg|png|webp))["\'][^>]*>',
                          html, re.IGNORECASE):
        url = m.group(1).strip()
        if not url or url in seen:
            continue
        # 仅保留带 video/v-cover 上下文的
        # 简单启发：检查前后 200 字符
        start = max(0, m.start() - 200)
        end = min(len(html), m.end() + 200)
        ctx = html[start:end]
        if not re.search(r'class=["\'][^"\']*(?:video|v-cover|player|cover)', ctx, re.IGNORECASE):
            continue
        seen.add(url)
        title_m = re.search(r'<[^>]*title=["\']([^"\']+)["\']', m.group(0))
        title = title_m.group(1) if title_m else ""
        items.append({
            "poster_url": url,
            "title": title,
            "source_tag": "video-cover-img",
        })

    return items[:30]  # 限制返回数


# ============================================================================
# 3. 背景图 CSS background-image 解析增强
# ============================================================================

# 匹配 background-image: url(...) 的更全面正则
BG_IMAGE_REGEX = re.compile(
    r'background(?:-image)?\s*:\s*'
    r'(?:url\(\s*["\']?([^"\')\s]+)["\']?\s*\)|'  # url() 形式
    r'([a-zA-Z][\w-]*\([^)]*\))|'  # gradient(...) 形式（跳过但匹配）
    r'([^;]+))',  # 其他形式（关键字等）
    re.IGNORECASE
)


def extract_bg_images_from_css(css_text: str) -> List[str]:
    """从 CSS 字符串提取 background-image URL。

    返回去重后的 URL 列表。
    """
    urls = []
    seen = set()
    for m in BG_IMAGE_REGEX.finditer(css_text):
        url = m.group(1) or m.group(3) or ""
        url = url.strip()
        if not url or url in seen:
            continue
        # 过滤 data: URI（一般无需处理）
        if url.startswith("data:"):
            continue
        # 过滤 CSS 关键字
        if url in ("none", "inherit", "initial", "unset"):
            continue
        seen.add(url)
        urls.append(url)
    return urls


def extract_bg_images_from_html(html: str) -> List[str]:
    """从 HTML 内嵌 style 提取 background-image URL。

    用于解析页面中 <div style="background-image:url(...)"> 的元素。
    """
    urls = []
    seen = set()
    # 匹配 style="..." 中的 background-image
    for m in re.finditer(r'style=["\']([^"\']+)["\']', html, re.IGNORECASE):
        style = m.group(1)
        bg_m = re.search(r'background(?:-image)?\s*:\s*url\(\s*["\']?([^"\')\s]+)["\']?\s*\)',
                         style, re.IGNORECASE)
        if bg_m:
            url = bg_m.group(1).strip()
            if url and url not in seen and not url.startswith("data:"):
                seen.add(url)
                urls.append(url)
    return urls


# ============================================================================
# 4. 数字热度综合评分（点赞×1 + 回复×5 + 浏览×0.1）
# ============================================================================

def compute_hot_score(like_count: int = 0, reply_count: int = 0,
                      view_count: int = 0,
                      weight_like: float = 1.0,
                      weight_reply: float = 5.0,
                      weight_view: float = 0.1) -> float:
    """综合热度评分（论坛/帖子/视频通用）。

    默认权重：
        - 点赞 × 1（用户主动行为）
        - 回复 × 5（深度互动）
        - 浏览 × 0.1（被动曝光）
    """
    return (like_count * weight_like
            + reply_count * weight_reply
            + view_count * weight_view)


def classify_hot_level(score: float,
                       thresholds: Tuple[float, float] = (100, 10000)) -> str:
    """根据热度分分级：cold / warm / hot / viral。

    默认阈值：
        - cold:  < 100
        - warm:  100-10000
        - hot:   10000-100000
        - viral: ≥ 100000
    """
    cold_max, hot_max = thresholds
    if score < cold_max:
        return "cold"
    if score < hot_max:
        return "warm"
    if score < hot_max * 10:
        return "hot"
    return "viral"


# ============================================================================
# 5. 日期灵活解析
# ============================================================================

RELATIVE_DATE_PATTERNS = [
    # "刚刚"/"刚刚发布"
    (r"^刚刚", lambda m: datetime.now()),
    # "X 分钟前"
    (r"(\d+)\s*分钟前", lambda m: datetime.now() - timedelta(minutes=int(m.group(1)))),
    # "X 小时前"
    (r"(\d+)\s*小时前", lambda m: datetime.now() - timedelta(hours=int(m.group(1)))),
    # "昨天"/"昨日"
    (r"^昨[天日]", lambda m: datetime.now() - timedelta(days=1)),
    # "前天"
    (r"^前天", lambda m: datetime.now() - timedelta(days=2)),
    # "X 天前" (X≤30)
    (r"(\d+)\s*天前", lambda m: datetime.now() - timedelta(days=int(m.group(1)))),
    # "X 周前"
    (r"(\d+)\s*周前", lambda m: datetime.now() - timedelta(weeks=int(m.group(1)))),
    # "X 月前"
    (r"(\d+)\s*月前", lambda m: datetime.now() - timedelta(days=int(m.group(1)) * 30)),
]

ABSOLUTE_DATE_PATTERNS = [
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%Y/%m/%d %H:%M:%S",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%Y年%m月%d日 %H:%M",
    "%Y年%m月%d日",
]


def parse_date_flex(text: str) -> Optional[datetime]:
    """灵活解析日期文本。

    支持：
        - 相对时间："刚刚"/"X 分钟前"/"X 小时前"/"昨天"/"X 天前"/"X 周前"/"X 月前"
        - 绝对时间：ISO 格式 / 中文格式 / 斜杠分隔

    解析失败返回 None。
    """
    if not text:
        return None
    text = text.strip()
    if not text:
        return None

    # 1. 相对时间
    for pattern, handler in RELATIVE_DATE_PATTERNS:
        m = re.search(pattern, text)
        if m:
            try:
                return handler(m)
            except (ValueError, TypeError):
                continue

    # 2. 绝对时间
    # 提取可能的日期片段
    m = re.search(r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?(?:\s+\d{1,2}:\d{1,2}(?::\d{1,2})?)?)", text)
    candidate = m.group(1) if m else text
    # 统一分隔符
    candidate = candidate.replace("年", "-").replace("月", "-").replace("日", "")
    candidate = candidate.replace("/", "-")
    for fmt in ABSOLUTE_DATE_PATTERNS:
        try:
            return datetime.strptime(candidate, fmt)
        except (ValueError, TypeError):
            continue
    return None


def format_relative_date(dt: datetime, now: Optional[datetime] = None) -> str:
    """把 datetime 转为人话相对时间（如 "3 小时前"）。

    Args:
        dt: 待格式化的时间
        now: 参考当前时间（默认 datetime.now()）
    """
    if dt is None:
        return ""
    now = now or datetime.now()
    delta = now - dt
    if delta.total_seconds() < 60:
        return "刚刚"
    if delta.total_seconds() < 3600:
        return f"{int(delta.total_seconds() // 60)} 分钟前"
    if delta.total_seconds() < 86400:
        return f"{int(delta.total_seconds() // 3600)} 小时前"
    if delta.days < 30:
        return f"{delta.days} 天前"
    if delta.days < 365:
        return f"{delta.days // 30} 月前"
    return f"{delta.days // 365} 年前"


# ============================================================================
# 6. 综合工具：广告意图分类（拉新/促活/留存/挽回）
# ============================================================================

AD_INTENT_KEYWORDS = {
    "拉新": ["新户", "新人", "首购", "首投", "新客", "首次", "注册", "开户", "首绑",
              "首刷", "0元", "1元起", "体验金", "开户礼", "专享", "邀您"],
    "促活": ["立即", "马上", "点击", "查看", "了解", "申请", "认购", "申购", "抢购",
              "秒杀", "限时", "抢购", "热销", "首发", "上新", "活动", "抽奖", "签到"],
    "留存": ["尊享", "VIP", "白金", "钻石", "高端", "私行", "私人银行", "专属",
              "定制", "贴心", "积分", "福利", "礼品", "好礼", "礼遇"],
    "挽回": ["回款", "召回", "回归", "回归礼", "想念", "等您回来", "欢迎回家"],
}


def classify_ad_intent(text: str) -> Tuple[str, int]:
    """根据广告话术判断意图（拉新/促活/留存/挽回）。

    Returns: (intent_name, hit_count)
    """
    if not text:
        return "其他", 0
    hits = []
    for intent, keywords in AD_INTENT_KEYWORDS.items():
        n = sum(1 for kw in keywords if kw in text)
        if n > 0:
            hits.append((intent, n))
    if not hits:
        return "其他", 0
    hits.sort(key=lambda x: x[1], reverse=True)
    return hits[0]


if __name__ == "__main__":
    print("ad_fetcher_enhance 自测")
    print("is_ad_text('限时抢购 新户专享'):", is_ad_text("限时抢购 新户专享"))
    print("extract_ad_score('限时抢购 新户专享 立减100'):", extract_ad_score("限时抢购 新户专享 立减100"))
    print("compute_hot_score(like=10, reply=20, view=5000):", compute_hot_score(10, 20, 5000))
    print("classify_hot_level(523.0):", classify_hot_level(523.0))
    print("parse_date_flex('3 小时前'):", parse_date_flex("3 小时前"))
    print("parse_date_flex('2026-08-09'):", parse_date_flex("2026-08-09"))
    print("parse_date_flex('昨天'):", parse_date_flex("昨天"))
    print("classify_ad_intent('新户专享 立减100'):", classify_ad_intent("新户专享 立减100"))
    print("extract_bg_images_from_html('<div style=\"background-image:url(/a.jpg)\">'):",
          extract_bg_images_from_html('<div style="background-image:url(/a.jpg)">'))