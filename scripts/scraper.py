# -*- coding: utf-8 -*-
"""
scraper.py - 核心爬虫（Playwright + Stealth + 移动端UA + 六级降级链）

负责访问15家金融APP的Web/H5首页（非登录状态），提取：
- 首页推荐产品清单（产品名/类型/收益率/风险等级）
- 首页全页截图
- 轮播广告图（调用 carousel_extractor 逐帧提取）

反爬策略（复用 cn-financial-scraper 成熟模式）：
- playwright-stealth 隐身 + 真实UA + 完整headers
- 随机延时3-6秒 + 指数退避重试
- 反爬页面关键词检测（403/验证码/系统繁忙）
- 遇验证码即降级标注，不破解

合规边界：仅爬取非登录公开Web页面，不存储登录态/个人信息。
"""

import os
import re
import time
import random
from datetime import datetime
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app_registry import AppConfig, get_app

# ============================================================
# 数据结构
# ============================================================

@dataclass
class Product:
    """推荐产品"""
    name: str = ""               # 产品名称
    product_type: str = ""       # 类型：基金/保险/理财/贷款/信用卡/贵金属/其他
    yield_rate: str = ""         # 收益率/业绩
    risk_level: str = ""         # 风险等级
    page_position: str = ""      # 页面位置
    detail_url: str = ""         # 详情链接


@dataclass
class CarouselFrame:
    """轮播广告图单帧"""
    frame_index: int = 0         # 第几帧（从1开始）
    image_path: str = ""         # 下载的图片本地路径
    image_url: str = ""          # 原始图片URL
    ocr_text: str = ""           # OCR提取的广告语
    ocr_confidence: float = 0.0
    needs_vision_verify: bool = True
    vision_result: Optional[Dict] = None  # 视觉模型校验结果
    page_position: str = ""      # 页面位置
    link_url: str = ""           # 跳转链接
    # v7.4 新增：来源页面（多页爬取时标识该帧来自哪个 page）
    page_index: int = 0          # 第几个 page（0=首页）
    page_url: str = ""           # 该帧所在页的 URL
    # v11: 广告强度/意图（此前入库列存在但采集侧从不赋值）
    ad_score: int = 0
    ad_intent: str = ""


@dataclass
class AdSlot:
    """v11: 归一化广告位——跨机构横向对比的最小可比单元。

    slot_id = 源 key | 位类型 | 归一化位置，保证同一类广告位可跨机构对齐；
    五类原始素材（轮播帧/文字广告/视频/产品/页面入口）统一收敛到本结构。
    """
    slot_id: str = ""
    slot_type: str = ""          # carousel/banner/text/video/product/entry/other
    slot_label: str = ""         # 中文名（首页轮播位/文字广告位/...）
    source_key: str = ""
    source_name: str = ""
    category: str = ""
    source_type: str = "app"
    raw_position: str = ""       # 页面原始 page_position 文本
    normalized_position: str = ""  # 归一化位置（跨机构可对齐）
    page_index: int = 0
    page_url: str = ""
    item_count: int = 0
    ad_score: int = 0            # 该位强度分（素材最大值）
    ad_intent: str = ""          # 该位主意图
    ad_text_samples: List[str] = field(default_factory=list)
    image_paths: List[str] = field(default_factory=list)
    link_urls: List[str] = field(default_factory=list)
    content_hashes: List[str] = field(default_factory=list)


@dataclass
class PageResult:
    """单个页面的爬取结果（v7.4 多页支持）"""
    page_index: int = 0         # 第几页（0=首页）
    url: str = ""               # 页面 URL
    title: str = ""             # 页面 title
    screenshot_path: str = ""   # 该页全页截图
    products: List[Product] = field(default_factory=list)
    carousel_frames: List[CarouselFrame] = field(default_factory=list)
    page_modules: List = field(default_factory=list)  # PageModule list
    page_positions: List[str] = field(default_factory=list)
    videos: List["VideoItem"] = field(default_factory=list)  # v10: 视频广告
    error: Optional[str] = None


@dataclass
class NewsItem:
    """媒体新闻条目"""
    title: str = ""
    url: str = ""
    publish_time: str = ""
    summary: str = ""
    author: str = ""
    content_hash: str = ""
    tags: str = ""
    sentiment: str = ""


@dataclass
class PostItem:
    """论坛/自媒体帖子"""
    title: str = ""
    url: str = ""
    content: str = ""
    author: str = ""
    publish_time: str = ""
    reply_count: int = 0
    like_count: int = 0
    view_count: int = 0
    content_hash: str = ""
    sentiment: str = ""


@dataclass
class TextAd:
    """文字广告"""
    ad_text: str = ""
    link_url: str = ""
    page_position: str = ""
    content_hash: str = ""
    ad_score: int = 0        # v10: 广告强度分（ad_fetcher_enhance 关键词命中数）
    ad_intent: str = ""      # v10: 广告意图（拉新/促活/留存/挽回）


@dataclass
class VideoItem:
    """视频广告（深度采集：下载→抽帧→OCR/视觉→转文字）"""
    title: str = ""
    video_url: str = ""
    video_path: str = ""
    poster_path: str = ""
    frame_paths: List[str] = field(default_factory=list)
    transcript: str = ""
    ocr_combined: str = ""
    duration_sec: float = 0.0
    publish_time: str = ""
    content_hash: str = ""


@dataclass
class ScrapeResult:
    """单次爬取结果（含多个页面的聚合）"""
    app_key: str = ""
    app_name: str = ""
    category: str = ""
    url: str = ""              # 兼容：首页 URL
    scrapable: str = ""
    timestamp: str = ""
    screenshot_path: str = ""  # 兼容：首页全页截图（来自 pages[0]）
    products: List[Product] = field(default_factory=list)         # 所有页面聚合
    carousel_frames: List[CarouselFrame] = field(default_factory=list)  # 所有页面聚合
    page_positions: List[str] = field(default_factory=list)        # 所有页面聚合
    page_modules: List = field(default_factory=list)              # 所有页面聚合
    pages: List[PageResult] = field(default_factory=list)         # v7.4：每个页面的详细数据
    notes: str = ""
    error: Optional[str] = None
    success: bool = False
    # ===== v8 多数据源结果 =====
    source_type: str = "app"     # app / website / media / forum / social
    news: List[NewsItem] = field(default_factory=list)
    posts: List[PostItem] = field(default_factory=list)
    text_ads: List[TextAd] = field(default_factory=list)
    videos: List[VideoItem] = field(default_factory=list)
    # ===== v11 广告位统一整合：归一化后的可比广告位 =====
    slots: List["AdSlot"] = field(default_factory=list)
    # ===== v10.2 爬取强化 C：错误分类（classify_crawl_error 的结果缓存于此） =====
    error_type: str = ""


# ============================================================
# UA 与 headers 配置
# ============================================================

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 "
    "Mobile/15E148 Safari/604.1"
)
DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

# ===== v10.2 爬取强化 A：UA 指纹池轮换 =====
# v10.1 及之前每个 context 都用同一对静态 UA，210 个源同一指纹容易被站点聚类识别。
# v10.2 起按 context 从池中随机轮换（MOBILE_UA/DESKTOP_UA 保留在池首以兼容旧引用）。
MOBILE_UA_POOL = [
    MOBILE_UA,
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 "
    "Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 "
    "Mobile/15E148 Safari/604.1",
    "Mozilla/5.0 (Linux; Android 14; Pixel 8) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 "
    "Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; SM-G9910) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 "
    "Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 12; HUAWEI Mate 40) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 "
    "Mobile Safari/537.36",
]
DESKTOP_UA_POOL = [
    DESKTOP_UA,
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/122.0.0.0 Safari/537.36 Edg/122.0.0.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/123.0.0.0 Safari/537.36",
]


def pick_user_agent(ua_type: str = "mobile", rng=None) -> str:
    """v10.2: 从 UA 指纹池随机取一个。rng 可注入 random.Random(seed) 供测试。"""
    pool = MOBILE_UA_POOL if ua_type == "mobile" else DESKTOP_UA_POOL
    chooser = rng if rng is not None else random
    return chooser.choice(pool)


# ===== v10.2 爬取强化 B：代理支持 =====
def build_proxy_options(proxy: Optional[str]) -> Optional[dict]:
    """v10.2: 解析代理字符串为 playwright proxy 参数。

    支持 "http://host:port" / "socks5://host:port" / "host:port"（缺省 http）。
    空值返回 None（不启用代理）；解析不出主机名视为非法同样返回 None。
    """
    if not proxy or not str(proxy).strip():
        return None
    p = str(proxy).strip()
    if "://" not in p:
        p = "http://" + p
    try:
        from urllib.parse import urlparse
        u = urlparse(p)
        host = u.hostname
    except Exception:
        return None
    if not host or " " in host:
        return None
    if (u.scheme or "http").lower() not in ("http", "https", "socks5", "socks4"):
        return None
    return {"server": p}


# ===== v10.3 图片魔数嗅检（统一真源） =====
def sniff_image_format(body: bytes) -> str:
    """v10.3: 按魔数判断响应体是否为图片，返回格式名（非图片返回 ""）。

    修复两处历史缺陷：
    - run.py._retry_download_frame 与 carousel_extractor._download_image 此前用
      8 字节切片对比 4/6 字节常量（body[:8] in [b'\\xff\\xd8\\xff\\xe0', ...]），
      JPEG/GIF/WEBP 永远判 False——重试通道把最常见的 JPEG 广告图全部拒收。
    - JPEG 变体只覆盖 JFIF/EXIF，漏 DQT(\\xdb)/Adobe(\\xee) 等。

    覆盖：png/jpg/gif/webp/bmp/avif。
    """
    if not body or len(body) < 12:
        return ""
    if body[:8] == b'\x89PNG\r\n\x1a\n':
        return "png"
    if body[:2] == b'\xff\xd8':          # 所有 JPEG 变体（JFIF/EXIF/DQT/Adobe…）
        return "jpg"
    if body[:6] in (b'GIF87a', b'GIF89a'):
        return "gif"
    if body[:4] == b'RIFF' and body[8:12] == b'WEBP':
        return "webp"
    if body[:2] == b'BM':
        return "bmp"
    if body[4:8] == b'ftyp' and body[8:12] == b'avif':
        return "avif"
    return ""


# ===== v10.2 爬取强化 C：爬取错误分类 =====
# 用于源健康度分析（crawl_health.py）与失败原因聚合。
ERROR_TYPES = (
    "anticrawl",    # 反爬拦截（403/429/验证码/人机验证）
    "network",      # 网络/超时（net::ERR / Timeout / SSL）
    "browser",      # 浏览器启动/崩溃（Executable 缺失 / Target closed）
    "playwright_missing",  # playwright 未安装
    "no_page",      # 无公开 Web 首页（不可爬，属预期）
    "parse",        # 页面解析/选择器失败
    "unknown",      # 未归类
)

_ERROR_KEYWORDS = [
    # (error_type, 关键词列表) —— 顺序即优先级：先具体后宽泛
    ("playwright_missing", ["playwright未安装", "playwright 未安装"]),
    ("no_page", ["无公开Web首页", "不可爬取"]),
    ("browser", ["浏览器启动失败", "Executable doesn't exist", "chrome-headless-shell",
                 "browser crashed", "Browser has been closed", "Target closed",
                 "browser has crashed"]),
    ("anticrawl", ["反爬", "403", "429", "451", "Forbidden", "验证码", "访问频率",
                   "安全验证", "人机验证", "too many requests", "access denied",
                   "请求过于频繁", "headless 特征暴露"]),
    ("network", ["net::ERR", "ERR_TIMED_OUT", "ERR_CONNECTION", "ERR_NAME",
                 "ERR_ABORTED", "ERR_CERT", "Timeout", "timeout", "超时",
                 "导航失败", "Navigation failed", "SSL", "Connection"]),
    ("parse", ["解析失败", "选择器", "提取失败", "selector"]),
]


def classify_crawl_error(error_text: Optional[str]) -> str:
    """v10.2: 把爬取失败信息归类为 ERROR_TYPES 之一（空/None → unknown）。"""
    if not error_text:
        return "unknown"
    text = str(error_text)
    for etype, keywords in _ERROR_KEYWORDS:
        if any(kw in text for kw in keywords):
            return etype
    return "unknown"


# ===== v10.2 爬取强化 D：SPA 域名外置 + 主机后缀匹配 =====
# v10.1 及之前硬编码在 _navigate_with_retry 内做 URL 子串匹配；
# v10.2 外置为模块级模式列表（按主机名精确/后缀匹配，"m.jd.com" 不再误伤
# "xxxm.jd.com.evil.com" 这类子串把戏），并支持 AppConfig.spa=True 单源声明。
SPA_DOMAIN_PATTERNS = ["jr.jd.com", "antfortune.com", "m.jd.com"]


def is_spa_url(url: str, extra_patterns=None) -> bool:
    """v10.2: 判断 URL 是否属于需延长渲染等待的 SPA 站点（主机名等于或以后缀匹配）。"""
    try:
        from urllib.parse import urlparse
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return False
    if not host:
        return False
    patterns = list(SPA_DOMAIN_PATTERNS) + list(extra_patterns or [])
    for pat in patterns:
        pat_host = str(pat).lower().strip().split("/")[0]
        if not pat_host:
            continue
        if host == pat_host or host.endswith("." + pat_host):
            return True
    return False


MOBILE_VIEWPORT = {"width": 390, "height": 844}   # iPhone 12
DESKTOP_VIEWPORT = {"width": 1920, "height": 1080}

COMMON_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
}

# 反爬页面关键词
ANTICRAWL_KEYWORDS = [
    "403", "Forbidden", "访问频率", "请输入验证码", "系统繁忙",
    "too many requests", "安全验证", "滑动验证", "人机验证",
    "access denied", "请求过于频繁",
]

# 产品类型关键词（用于启发式识别）
PRODUCT_TYPE_KEYWORDS = {
    "基金": ["基金", "混合", "股票型", "债券型", "指数", "ETF", "联接", "定投"],
    "保险": ["保险", "年金", "寿险", "健康险", "意外险", "重疾"],
    "理财": ["理财", "稳享", "添利", "财富", "计划", "专属理财", "净值型"],
    "贷款": ["贷", "e贷", "信用贷", "消费贷", "房抵贷", "网捷贷"],
    "信用卡": ["信用卡", "白金卡", "钻石卡", "百夫长"],
    "贵金属": ["金", "积存", "熊猫金币", "实物金", "账户外汇", "外汇"],
    "存款": ["存单", "存额", "大额存单", "结构性存款", "礼仪存单"],
}


def detect_product_type(text: str) -> str:
    """根据文本启发式识别产品类型"""
    for ptype, keywords in PRODUCT_TYPE_KEYWORDS.items():
        if any(kw in text for kw in keywords):
            return ptype
    return "其他"


# ============================================================
# 核心爬虫
# ============================================================

class AppScraper:
    """单个APP的爬取器"""

    def __init__(self, headless: bool = True, render_wait: int = 5, max_retries: int = 2,
                 proxy: Optional[str] = None):
        self.headless = headless
        self.default_render_wait = render_wait  # 默认 JS 渲染等待秒数
        self.max_retries = max_retries
        self.proxy = proxy  # v10.2 爬取强化 B：代理（"http://host:port" / "socks5://host:port"）

    def _launch_browser(self, playwright):
        """v10.3: 只启动浏览器（含代理与降级链），不建 context。

        抽自 _create_browser_context 的 launch 部分——批量共享浏览器路径
        （scrape_apps）此前为拿 browser 不得不建一个 context 再立刻关掉，
        每次浏览器崩溃重建都白费一次 stealth 初始化。
        """
        launch_kwargs = {
            "args": [
                "--disable-blink-features=AutomationControlled",
                "--disable-features=IsolateOrigins,site-per-process",
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
                "--lang=zh-CN",
            ],
        }
        if not self.headless:
            launch_kwargs["headless"] = False
        else:
            launch_kwargs["headless"] = True
        # v10.2 爬取强化 B：代理（非法/空代理静默忽略，不阻断采集）
        proxy_dict = build_proxy_options(self.proxy)
        if proxy_dict:
            launch_kwargs["proxy"] = proxy_dict
            print(f"    🌐 启用代理: {proxy_dict['server']}")

        last_err = None
        # 第一次尝试按 headless 模式启动
        try:
            browser = playwright.chromium.launch(**launch_kwargs)
        except Exception as e:
            last_err = e
            err = str(e)
            if "Executable doesn't exist" in err or "chrome-headless-shell" in err or "chromium_headless_shell" in err:
                # headless-shell 缺失：尝试完整 chromium
                if self.headless:
                    print(f"    ⚠️ chrome-headless-shell 缺失，fallback 到完整 chromium（有窗口模式）")
                    try:
                        browser = playwright.chromium.launch(headless=False)
                    except Exception as e2:
                        last_err = e2
                        err2 = str(e2)
                        # 完整 chromium 也没装
                        if "Executable doesn't exist" in err2:
                            raise RuntimeError(
                                f"Playwright 浏览器未安装。\n"
                                f"  详情 1: {err[:150]}\n"
                                f"  详情 2: {err2[:150]}\n"
                                f"  解决  : 运行 `python scripts/setup.py` 自动装"
                            )
                        raise
                else:
                    # 用户指定了 no-headless，但浏览器缺失
                    if "Executable doesn't exist" in err:
                        raise RuntimeError(
                            f"Playwright 浏览器未安装。\n"
                            f"  详情: {err[:200]}\n"
                            f"  解决: 运行 `python scripts/setup.py` 自动装"
                        )
                    raise
            else:
                raise

        return browser

    def _create_browser_context(self, playwright, app_config: AppConfig):
        """创建浏览器上下文（stealth + UA + viewport）

        v1.40+ headless 走 chrome-headless-shell；如果没装，自动
        fallback 到 headless=False 走完整 chromium（虽然有窗口但能跑）。

        如果完整 chromium 也没装，提示用户跑 setup.py。

        v10.3: launch 部分抽为 _launch_browser（批量路径不再建了又关）。
        """
        browser = self._launch_browser(playwright)

        ua = pick_user_agent(app_config.ua_type)  # v10.2 爬取强化 A：UA 池轮换
        viewport = MOBILE_VIEWPORT if app_config.ua_type == "mobile" else DESKTOP_VIEWPORT

        context = browser.new_context(
            user_agent=ua,
            viewport=viewport,
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
            extra_http_headers=COMMON_HEADERS,
            ignore_https_errors=True,  # Enhanced: handle self-signed certs
        )

        # 应用 stealth 隐身（可选，缺失时降级）
        try:
            from playwright_stealth import Stealth
            stealth = Stealth()
            # playwright-stealth 2.x: apply_stealth_sync 就地修改 context，不返回值
            if hasattr(stealth, "apply_stealth_sync"):
                stealth.apply_stealth_sync(context)
        except ImportError:
            pass  # stealth 未安装，降级运行
        except Exception:
            pass  # stealth 应用失败，降级运行

        return browser, context

    def _detect_anticrawl(self, page, response=None) -> Optional[str]:
        """检测反爬页面，返回命中关键词或None

        v10 增强：
        - 检查 HTTP 状态码（403/429/451）
        - 验证码 iframe/img 检测（验证码常嵌在 iframe 或 img 中）
        - 多轮 body 采样（重 SPA 页面正文在后部时不再漏检）
        - headless 特征自检（navigator.webdriver 等）
        """
        # 1. HTTP 状态码
        if response is not None:
            try:
                status = response.status
                if status in (403, 429, 451):
                    return f"HTTP {status} 反爬状态码"
            except Exception:
                pass
        # 2. 标题关键词
        try:
            title = page.title()
            if title and any(kw.lower() in title.lower() for kw in ["403", "forbidden", "error", "验证", "安全"]):
                return f"标题疑似反爬: {title}"
        except Exception:
            pass
        # 3. 多轮 body 采样（首 2000 + 中部 2000 + 尾部 2000）
        try:
            body_text = page.inner_text("body") or ""
            samples = [body_text[:2000], body_text[len(body_text)//2:len(body_text)//2+2000],
                       body_text[-2000:]]
            for kw in ANTICRAWL_KEYWORDS:
                if any(kw.lower() in s.lower() for s in samples):
                    return f"页面命中反爬关键词: {kw}"
        except Exception:
            pass
        # 4. 验证码 iframe / img 检测
        try:
            cap_signs = ["captcha", "verify", "验证码", "安全验证", "滑动验证"]
            for fr in page.frames:
                try:
                    fhtml = fr.content()[:8000].lower()
                except Exception:
                    continue
                if any(s in fhtml for s in cap_signs):
                    return "检测到验证码 iframe"
            imgs = page.query_selector_all("img[src*='captcha'], img[src*='verify'], img[alt*='验证码']")
            if imgs:
                return "检测到验证码图片"
        except Exception:
            pass
        # 5. headless 特征自检
        try:
            webdriver = page.evaluate("navigator.webdriver")
            if webdriver:
                return "headless 特征暴露（navigator.webdriver=True）"
        except Exception:
            pass
        return None

    def _navigate_with_retry(self, page, url: str, app_config: AppConfig) -> bool:
        """带退避重试的页面导航（v7.5 增强）
        Returns: True 成功, False 失败

        增强点：
        - networkidle 超时自动降级为 domcontentloaded + 额外等待
        - 导航超时 45s（金融站点响应慢）
        - 自动关闭 cookie 弹窗
        - DOM 稳定性检测替代固定 sleep
        - 页面整体超时保护（90s 硬上限）
        - SPA 页面额外等待（京东金融等重度JS应用）
        """
        needs_js = app_config.needs_js
        render_wait = app_config.render_wait if hasattr(app_config, "render_wait") else self.default_render_wait
        nav_timeout = 45000  # 45s (enhanced: was 30s)

        # SPA 检测：京东金融等重度依赖JS的应用需要更长等待
        # v10.2 爬取强化 D：主机名后缀匹配（is_spa_url）+ AppConfig.spa 单源声明
        is_spa = is_spa_url(url) or bool(getattr(app_config, "spa", False))
        if is_spa:
            render_wait = max(render_wait, 10)  # SPA至少等10秒
            print(f"    📱 检测到SPA页面，增加渲染等待到 {render_wait}s")

        for attempt in range(self.max_retries + 1):
            try:
                # Strategy: try networkidle first for JS sites, fallback to domcontentloaded
                if needs_js:
                    try:
                        page.goto(url, wait_until="networkidle", timeout=nav_timeout)
                    except Exception as nav_err:
                        # v10.3 修复: 仅超时才降级重试——此前 except Exception 把
                        # DNS 失败/连接拒绝/证书错误等必然失败也吞掉，再白白
                        # 等 45s 二次 goto 同一个坏 URL
                        err_text = str(nav_err)
                        if "timeout" not in err_text.lower() and "Timeout" not in err_text:
                            raise
                        print(f"    ⚠️ networkidle 超时，降级为 domcontentloaded...")
                        page.goto(url, wait_until="domcontentloaded", timeout=nav_timeout)
                        # SPA页面需要额外等待JS渲染
                        if is_spa:
                            print(f"    ⏳ SPA页面额外等待 5s...")
                            time.sleep(5)
                else:
                    page.goto(url, wait_until="domcontentloaded", timeout=nav_timeout)

                # Dismiss cookie/privacy popups (common on Chinese financial sites)
                self._dismiss_popups(page)

                # Intelligent wait: DOM stability check instead of fixed sleep
                if needs_js:
                    print(f"    等待 JS 渲染 (最多 {render_wait}s)...")
                    self._wait_for_dom_stable(page, max_wait=render_wait)
                else:
                    self._wait_for_dom_stable(page, max_wait=3)

                # SPA额外检查：等待关键元素出现
                if is_spa:
                    self._wait_for_spa_content(page, max_wait=8)

                # 检测反爬
                anticrawl = self._detect_anticrawl(page)
                if anticrawl:
                    if attempt < self.max_retries:
                        delay = (2 ** attempt) * 3 + random.uniform(1, 3)
                        print(f"    ⚠️ {anticrawl}，{delay:.1f}秒后重试({attempt+1}/{self.max_retries})")
                        time.sleep(delay)
                        continue
                    else:
                        print(f"    ❌ 反爬持续: {anticrawl}")
                        return False
                return True

            except Exception as e:
                if attempt < self.max_retries:
                    delay = (2 ** attempt) * 3 + random.uniform(1, 3)
                    print(f"    ⚠️ 导航失败: {e}，{delay:.1f}秒后重试({attempt+1}/{self.max_retries})")
                    time.sleep(delay)
                else:
                    print(f"    ❌ 导航最终失败: {e}")
                    return False
        return False

    def _wait_for_spa_content(self, page, max_wait: int = 8, interval: float = 1.0):
        """等待SPA页面内容加载（针对京东金融等重度JS应用）

        检查页面是否包含有意义的内容，而不仅仅是骨架屏。
        """
        try:
            elapsed = 0.0
            while elapsed < max_wait:
                page.wait_for_timeout(int(interval * 1000))
                elapsed += interval

                # 检查是否有实际内容（非空文本、非加载状态）
                has_content = page.evaluate("""() => {
                    // 检查是否有非空文本节点
                    const textNodes = document.querySelectorAll('p, h1, h2, h3, h4, h5, h6, span, div, li, td');
                    let hasText = false;
                    for (const node of textNodes) {
                        if (node.textContent.trim().length > 5) {
                            hasText = true;
                            break;
                        }
                    }

                    // 检查是否有图片加载
                    const images = document.querySelectorAll('img[src]:not([src=""])');
                    const hasImages = images.length > 0;

                    // 检查是否有链接
                    const links = document.querySelectorAll('a[href]:not([href=""])');
                    const hasLinks = links.length > 0;

                    // 检查是否不是骨架屏/加载状态
                    const isLoading = document.querySelector('.loading, .skeleton, [class*=loading], [class*=skeleton]');

                    return hasText && (hasImages || hasLinks) && !isLoading;
                }""")

                if has_content:
                    print(f"    ✅ SPA内容已加载 ({elapsed:.1f}s)")
                    return

            print(f"    ⚠️ SPA等待超时 ({max_wait}s)，继续处理...")
        except Exception as e:
            print(f"    ⚠️ SPA等待异常: {e}")

    def _setup_resource_blocking(self, page):
        """拦截不必要的资源（字体/统计/广告脚本），加速页面加载

        金融站点通常加载大量统计脚本（百度统计/CNZZ/GrowingIO等），
        拦截这些可以减少 30-50% 的加载时间。

        v10: media 资源不再全拦 —— 本工具要采集站内视频广告（poster/src），
        全拦会导致 video 元素拿不到 src。改为只拦截第三方广告/统计域名上的 media。
        """
        BLOCKED_RESOURCE_TYPES = {"font"}
        # BUG FIX(v7.5-2): 曾把 "advertising" 列入拦截关键词，但本工具的全部目的
        # 就是采集广告横幅 —— banner CDN 路径含 advertising 的请求会被 route.abort()
        # 直接拦掉，轮播图抓不到。真正的第三方广告网络（doubleclick / googlesyndication）
        # 才需要拦。此处只保留统计与真广告联盟域名。
        BLOCKED_URL_KEYWORDS = [
            "google-analytics", "googletagmanager", "baidu.com/hm",
            "cnzz.com", "growingio", "sensorsdata", "umeng.com",
            "doubleclick", "googlesyndication",
            "facebook.com/tr", "hotjar", "clarity.ms",
        ]
        # v10: 第三方广告视频域名（拦截其 media，防止恶意重定向/超大流量）
        AD_VIDEO_DOMAINS = [
            "doubleclick.net", "googlevideo.com", "adservice.google",
            "adsafeprotected.com", "moatads.com",
        ]

        def _handle_route(route):
            try:
                req = route.request
                url_lower = req.url.lower()
                # Block by resource type（media 仅拦第三方广告域）
                if req.resource_type in BLOCKED_RESOURCE_TYPES:
                    route.abort()
                    return
                if req.resource_type == "media" and any(
                        d in url_lower for d in AD_VIDEO_DOMAINS):
                    route.abort()
                    return
                # Block by URL keywords (analytics/ads)
                if any(kw in url_lower for kw in BLOCKED_URL_KEYWORDS):
                    route.abort()
                    return
                route.continue_()
            except Exception:
                try:
                    route.continue_()
                except Exception:
                    pass

        try:
            page.route("**/*", _handle_route)
        except Exception:
            pass  # Route setup failed, continue without blocking

    def _dismiss_popups(self, page):
        """自动关闭 cookie/隐私/弹窗（金融站点常见）

        v7.5 增强：
        - 增加更多中文金融站点常见弹窗选择器
        - 处理全屏遮罩层（overlay）
        - 处理 iframe 弹窗
        """
        popup_selectors = [
            ".cookie-close", ".cookie-accept", "[class*='cookie'] button",
            ".modal-close", ".popup-close", "[class*='dialog'] .close",
            "[class*='notice'] .close", ".layer-close", ".banner-close",
            "button:has-text('确定')", "button:has-text('关闭')",
            "button:has-text('我知道了')", "button:has-text('同意')",
            "button:has-text('知道了')", "button:has-text('跳过')",
            "button:has-text('暂不')", "button:has-text('取消')",
            "a:has-text('关闭')", ".J-close", ".close-btn",
            "[class*='mask'] .close", "[class*='overlay'] .close",
            "[class*='popup'] .close", "[class*='modal'] .close",
            ".dialog-close", ".notice-close", ".ad-close",
            "[class*='guide'] .close", "[class*='splash'] .close",
        ]
        for sel in popup_selectors:
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    el.click(timeout=1000)
                    page.wait_for_timeout(200)
            except Exception:
                pass

        # Handle full-screen overlay masks (common on Chinese finance apps)
        try:
            page.evaluate("""() => {
                // Remove fixed/absolute overlays that cover the page
                // v10.3 修复: [class*=ad] 匹配任何含 "ad" 的词（download/header/bread...），
                // 收窄为明确的广告类名模式（ad-xxx / xxx-ad / ad_xxx / advert 等）
                const overlays = document.querySelectorAll(
                    '[class*=mask], [class*=overlay], [class*=splash], [class*=guide], ' +
                    '[class*="ad-"], [class*="-ad"], [class*="ad_"], [class*="_ad"], ' +
                    '[class^="ad"], [class$="ad"], [class*="advert"], [class*="popup"]'
                );
                for (const el of overlays) {
                    const style = window.getComputedStyle(el);
                    const rect = el.getBoundingClientRect();
                    // Only remove if it covers most of the viewport
                    if ((style.position === 'fixed' || style.position === 'absolute') &&
                        rect.width > window.innerWidth * 0.5 &&
                        rect.height > window.innerHeight * 0.5 &&
                        style.zIndex > 100) {
                        el.remove();
                    }
                }
            }""")
        except Exception:
            pass

    def _wait_for_dom_stable(self, page, max_wait: int = 5, interval: float = 0.5):
        """等待 DOM 稳定（替代固定 sleep）

        每 interval 秒检查一次 DOM 元素数，连续两次相同则认为稳定。
        最多等 max_wait 秒。
        """
        try:
            prev_count = 0
            stable_hits = 0
            elapsed = 0.0
            while elapsed < max_wait:
                page.wait_for_timeout(int(interval * 1000))
                elapsed += interval
                try:
                    curr_count = page.evaluate("document.querySelectorAll('*').length")
                except Exception:
                    break
                if curr_count == prev_count and curr_count > 0:
                    stable_hits += 1
                    if stable_hits >= 2:  # 2 consecutive stable checks
                        break
                else:
                    stable_hits = 0
                prev_count = curr_count
        except Exception:
            # Fallback: just wait a bit
            time.sleep(min(2, max_wait))

    def _extract_products(self, page, app_config: AppConfig) -> List[Product]:
        """提取首页推荐产品清单

        策略：
        1. 优先用 app_config.product_selector 尝试匹配
        2. 通用启发式兜底：识别含产品关键词的文本块

        v10 增强：
        - 提取前滚动页面触发懒加载产品卡
        - yield_rate / risk_level 正则提取（此前字段永远为空）
        """
        products = []
        seen_names = set()

        # v10: 懒加载触发 — 分段滚动到页面中部，触发 IntersectionObserver 加载
        try:
            page.evaluate("""() => {
                const h = document.body.scrollHeight;
                window.scrollTo(0, Math.min(h * 0.6, 1200));
            }""")
            page.wait_for_timeout(800)
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(400)
        except Exception:
            pass

        # 策略1：用配置的选择器尝试
        if app_config.product_selector:
            for sel in app_config.product_selector.split(","):
                sel = sel.strip()
                if not sel:
                    continue
                try:
                    elements = page.query_selector_all(sel)
                    for el in elements[:30]:  # 限制数量
                        text = el.inner_text().strip()
                        if not text or len(text) < 2:
                            continue
                        # 提取链接
                        href = ""
                        try:
                            link = el.query_selector("a") or el
                            href = link.get_attribute("href") or ""
                        except Exception:
                            pass
                        # 清理文本（取第一行或前40字）
                        name = text.split("\n")[0].strip()[:60]
                        if name and name not in seen_names:
                            seen_names.add(name)
                            products.append(Product(
                                name=name,
                                product_type=detect_product_type(text),
                                yield_rate=self._extract_yield_rate(text),
                                risk_level=self._extract_risk_level(text),
                                page_position=self._guess_position(sel),
                                detail_url=href,
                            ))
                except Exception:
                    continue

        # 策略2：通用启发式兜底（如果策略1没提取到足够产品）
        if len(products) < 3:
            heuristic_products = self._heuristic_extract_products(page)
            for p in heuristic_products:
                if p.name not in seen_names:
                    seen_names.add(p.name)
                    products.append(p)

        return products

    @staticmethod
    def _extract_yield_rate(text: str) -> str:
        """v10: 从产品文本提取收益率/业绩（如 "年化3.2%"、"业绩比较基准4.5%"）。"""
        if not text:
            return ""
        # 优先带语境：年化/预期/业绩比较基准/七日年化
        for pat in [
            r"(?:年化|预期年化|业绩比较基准|七日年化|业绩基准)\s*[（(]?[：:]?\s*(\d+(?:\.\d+)?)\s*%",
            r"(\d+(?:\.\d+)?)\s*%",
        ]:
            m = re.search(pat, text)
            if m:
                return m.group(1) + "%"
        return ""

    @staticmethod
    def _extract_risk_level(text: str) -> str:
        """v10: 从产品文本提取风险等级（如 "中低风险"、"R2"）。"""
        if not text:
            return ""
        m = re.search(r"(低|中低|中|中高|高)\s*风险", text)
        if m:
            return m.group(1) + "风险"
        m = re.search(r"\bR([1-5])\b", text)
        if m:
            return "R" + m.group(1)
        return ""

    def _heuristic_extract_products(self, page) -> List[Product]:
        """通用启发式提取产品（基于关键词）"""
        products = []
        try:
            # 收集所有链接和文本块
            items = page.query_selector_all("a, .item, .product, li, .card, .floor-item")
            for el in items[:80]:
                try:
                    text = el.inner_text().strip()
                    if not text or len(text) < 4 or len(text) > 80:
                        continue
                    # 检查是否含产品关键词
                    first_line = text.split("\n")[0].strip()
                    ptype = detect_product_type(first_line)
                    if ptype == "其他":
                        # 也匹配收益率/风险等金融特征
                        if not re.search(r"\d+(\.\d+)?%|年化|收益|风险|七日|万份", text):
                            continue
                        ptype = "理财"
                    href = el.get_attribute("href") or ""
                    products.append(Product(
                        name=first_line[:60],
                        product_type=ptype,
                        yield_rate=self._extract_yield_rate(text),
                        risk_level=self._extract_risk_level(text),
                        page_position="首页推荐位",
                        detail_url=href,
                    ))
                    if len(products) >= 20:
                        break
                except Exception:
                    continue
        except Exception:
            pass
        return products

    def _guess_position(self, selector: str) -> str:
        """根据选择器猜测页面位置"""
        s = selector.lower()
        if "banner" in s or "swiper" in s or "carousel" in s or "focus" in s:
            return "顶部轮播区"
        if "hot" in s or "recommend" in s or "search" in s:
            return "热门推荐区"
        if "list" in s or "item" in s or "product" in s:
            return "产品列表区"
        return "首页推荐位"

    def _take_screenshot(self, page, app_key: str, screenshots_dir: str) -> str:
        """首页全页截图"""
        os.makedirs(screenshots_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(screenshots_dir, f"{app_key}_{ts}.png")
        try:
            page.screenshot(path=path, full_page=True)
            return path
        except Exception as e:
            print(f"    ⚠️ 截图失败: {e}")
            return ""

    def scrape(self, app_config: AppConfig, base_data_dir: str) -> ScrapeResult:
        """爬取单个APP首页

        Args:
            app_config: APP配置
            base_data_dir: data目录路径

        Returns:
            ScrapeResult
        """
        result = ScrapeResult(
            app_key=app_config.key,
            app_name=app_config.name,
            category=app_config.category,
            url=app_config.url,
            scrapable=app_config.scrapable,
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            notes=app_config.notes,
        )

        # 不可爬的APP（如蚂蚁财富）
        if app_config.scrapable == "none":
            result.notes = app_config.notes
            result.error = "该APP无公开Web首页，不可爬取"
            print(f"  ⏭️ {app_config.name}: 不可爬取（无公开Web首页）")
            if app_config.manual_hint:
                print(f"     手动补充指引: {app_config.manual_hint[:60]}...")
            return result

        print(f"  🔍 爬取 {app_config.name}: {app_config.url}")

        screenshots_dir = os.path.join(base_data_dir, "screenshots")
        carousel_dir = os.path.join(base_data_dir, "carousel_images", app_config.name)

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            result.error = "playwright未安装，请运行 pip install playwright && playwright install chromium"
            print(f"  ❌ {result.error}")
            return result

        try:
            with sync_playwright() as pw:
                browser, context = self._create_browser_context(pw, app_config)
                page = context.new_page()

                # Block unnecessary resources to speed up loading
                self._setup_resource_blocking(page)

                try:
                    # 导航（带重试）
                    if not self._navigate_with_retry(page, app_config.url, app_config):
                        result.error = "页面导航失败（反爬或超时）"
                        result.success = False  # v7.2: 显式标记，与 run.py 统计口径一致
                        result.notes = f"{app_config.notes}；本次爬取遇到反爬或超时，已降级标注。"
                        # 仍尝试截图作为证据
                        self._take_screenshot(page, app_config.key, screenshots_dir)
                        return result

                    # 提取推荐产品
                    print(f"    提取推荐产品...")
                    products = self._extract_products(page, app_config)
                    result.products = products
                    print(f"    发现 {len(products)} 个推荐产品")

                    # 首页全页截图
                    print(f"    首页截图...")
                    result.screenshot_path = self._take_screenshot(page, app_config.key, screenshots_dir)

                    # 页面位置说明
                    result.page_positions = self._describe_page_layout(page, products)

                    # 提取轮播广告图（调用 carousel_extractor）
                    print(f"    提取轮播广告图...")
                    try:
                        from carousel_extractor import extract_carousel_frames
                        frames = extract_carousel_frames(
                            page=page,
                            app_config=app_config,
                            output_dir=carousel_dir,
                            context=context,
                        )
                        result.carousel_frames = frames
                        print(f"    发现 {len(frames)} 帧轮播广告图")
                    except Exception as e:
                        print(f"    ⚠️ 轮播图提取失败: {e}")
                        result.notes += f"；轮播图提取异常: {e}"

                    # Extract page modules (nav/card/entry/tab)
                    try:
                        from page_module_extractor import extract_modules_safe
                        result.page_modules = extract_modules_safe(page, app_config.key)
                        if result.page_modules:
                            print(f"    \u53d1\u73b0 {len(result.page_modules)} \u4e2a\u9875\u9762\u6a21\u5757")
                    except Exception as e:
                        print(f"    \u26a0\ufe0f \u9875\u9762\u6a21\u5757\u62bd\u53d6\u5931\u8d25: {e}")

                    # v10: 视频广告（poster + src 轻量提取）
                    try:
                        result.videos = extract_videos(
                            page, app_config,
                            output_dir=os.path.join(carousel_dir, "videos"))
                        if result.videos:
                            print(f"    发现 {len(result.videos)} 个视频广告")
                    except Exception as e:
                        print(f"    ⚠️ 视频广告提取失败: {e}")

                    result.success = True
                    return result

                finally:
                    context.close()
                    browser.close()

        except Exception as e:
            result.error = f"爬取异常: {e}"
            print(f"  ❌ {app_config.name} 爬取异常: {e}")
            return result

    def _scrape_with_browser(self, browser, app_config: AppConfig, base_data_dir: str,
                             per_app_timeout: float = 180.0) -> ScrapeResult:
        """Use an existing browser instance to scrape a single app (browser reuse optimization)

        v10: per_app_timeout 单 APP 软超时 — 页面循环每步检查耗时，
        超时提前返回部分结果（防单个卡死 APP 拖垮整批采集）。

        Args:
            browser: Playwright Browser instance (already launched)
            app_config: APP config
            base_data_dir: data directory path
            per_app_timeout: 单 APP 最大耗时（秒，默认 180）

        Returns:
            ScrapeResult

        v7.4 BUG FIX: 重构 try/finally/except 结构。原实现嵌套错误导致模块无法
        import；现改为单层 try/except/finally（外层管异常+关 context），不再嵌套。
        """
        result = ScrapeResult(
            app_key=app_config.key,
            app_name=app_config.name,
            category=app_config.category,
            url=app_config.url,
            scrapable=app_config.scrapable,
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            notes=app_config.notes,
        )

        print(f"  🔍 爬取 {app_config.name}: {app_config.url}")

        screenshots_dir = os.path.join(base_data_dir, "screenshots")
        carousel_dir = os.path.join(base_data_dir, "carousel_images", app_config.name)

        # Create a fresh context for this app (isolates cookies/storage)
        ua = pick_user_agent(app_config.ua_type)  # v10.2 爬取强化 A：UA 池轮换
        viewport = MOBILE_VIEWPORT if app_config.ua_type == "mobile" else DESKTOP_VIEWPORT

        context = None  # 初始化以便 finally 中判断
        t_start = time.time()  # v10: 单 APP 超时计时
        try:
            context = browser.new_context(
                user_agent=ua,
                viewport=viewport,
                locale="zh-CN",
                timezone_id="Asia/Shanghai",
                extra_http_headers=COMMON_HEADERS,
                ignore_https_errors=True,
            )

            # Apply stealth
            try:
                from playwright_stealth import Stealth
                stealth = Stealth()
                if hasattr(stealth, "apply_stealth_sync"):
                    stealth.apply_stealth_sync(context)
            except Exception:
                pass

            page = context.new_page()

            # Block unnecessary resources to speed up loading
            self._setup_resource_blocking(page)

            # v7.4: 多页爬取 — 每个 page 都做 navigate + screenshot + extract + carousel + modules
            from app_registry import expand_app_pages
            page_urls = expand_app_pages(app_config)
            total_pages = len(page_urls)

            any_page_success = False
            for p_idx, page_url in enumerate(page_urls):
                # v10: 单 APP 软超时检查
                if time.time() - t_start > per_app_timeout:
                    result.notes += f"[单APP超时保护:{per_app_timeout:.0f}s，已处理 {p_idx}/{total_pages} 页]"
                    print(f"    ⚠️ {app_config.name} 超时保护触发（{per_app_timeout:.0f}s），返回部分结果")
                    break
                page_label = "首页" if p_idx == 0 else f"页面 {p_idx + 1}/{total_pages}"
                print(f"    [{page_label}] {page_url}")
                page_result = PageResult(page_index=p_idx, url=page_url)
                page_carousel_dir = os.path.join(carousel_dir, f"page_{p_idx + 1}")
                page_screenshots_dir = os.path.join(screenshots_dir, app_config.key)
                if not self._navigate_with_retry(page, page_url, app_config):
                    page_result.error = f"页面 {page_url} 导航失败（反爬或超时）"
                    result.pages.append(page_result)
                    continue

                try:
                    page_result.products = self._extract_products(page, app_config)
                    if page_result.products:
                        print(f"      发现 {len(page_result.products)} 个推荐产品")
                except Exception as e:
                    print(f"      ⚠️ 产品提取失败: {e}")

                try:
                    page_result.screenshot_path = self._take_screenshot(page, app_config.key, page_screenshots_dir)
                except Exception as e:
                    print(f"      ⚠️ 截图失败: {e}")

                try:
                    page_result.page_positions = self._describe_page_layout(page, page_result.products)
                except Exception:
                    pass

                try:
                    from carousel_extractor import extract_carousel_frames
                    frames = extract_carousel_frames(
                        page=page, app_config=app_config,
                        output_dir=page_carousel_dir, context=context,
                    )
                    # BUG FIX(v7.5-1): extract_carousel_frames 每次调用都从 1 重新编号，
                    # 多页 APP 会产出重复的 frame_index。写库时 (app_key, frame_index)
                    # 撞键，diff_engine 按 frame_index 建字典时后写覆盖先写 → 静默丢帧。
                    # 此处按已收集帧数做全局偏移，保证单次采集内 frame_index 唯一。
                    index_offset = len(result.carousel_frames)
                    for f in frames:
                        f.page_index = p_idx
                        f.page_url = page_url
                        f.frame_index += index_offset
                    page_result.carousel_frames = frames
                    if frames:
                        print(f"      发现 {len(frames)} 帧轮播广告图")
                except Exception as e:
                    print(f"      ⚠️ 轮播图提取失败: {e}")

                try:
                    from page_module_extractor import extract_modules_safe
                    page_result.page_modules = extract_modules_safe(page, app_config.key)
                    if page_result.page_modules:
                        print(f"      发现 {len(page_result.page_modules)} 个页面模块")
                except Exception as e:
                    print(f"      ⚠️ 页面模块抽取失败: {e}")

                # v10: 视频广告（poster + src 轻量提取）
                try:
                    video_dir = os.path.join(carousel_dir, f"page_{p_idx + 1}", "videos")
                    videos = extract_videos(page, app_config, output_dir=video_dir)
                    page_result.videos = videos
                    if videos:
                        print(f"      发现 {len(videos)} 个视频广告")
                except Exception as e:
                    print(f"      ⚠️ 视频广告提取失败: {e}")

                result.pages.append(page_result)
                result.products.extend(page_result.products)
                result.carousel_frames.extend(page_result.carousel_frames)
                result.page_modules.extend(page_result.page_modules)
                result.page_positions.extend(page_result.page_positions)
                result.videos.extend(getattr(page_result, "videos", []) or [])
                any_page_success = True

            # 兼容字段：取首页
            if result.pages:
                first = result.pages[0]
                result.screenshot_path = first.screenshot_path
                result.url = first.url

            if any_page_success:
                result.success = True
            else:
                result.notes = f"{app_config.notes}；本次爬取所有页面都遇到反爬或超时，已降级标注。"
            return result

        except Exception as e:
            result.error = f"爬取异常: {e}"
            print(f"  ❌ {app_config.name} 爬取异常: {e}")
            return result
        finally:
            if context:
                try:
                    context.close()
                except Exception:
                    pass

    def _describe_page_layout(self, page, products: List[Product]) -> List[str]:
        """描述页面布局（各推荐位/广告位的位置）"""
        positions = []
        try:
            # 检测常见布局元素
            banner = page.query_selector_all(".banner, .swiper, .carousel, .focus")
            if banner:
                positions.append(f"顶部轮播广告区: 检测到 {len(banner)} 个轮播组件")

            # 统计产品在各区域的分布
            pos_count = {}
            for p in products:
                pos_count[p.page_position] = pos_count.get(p.page_position, 0) + 1
            for pos, cnt in pos_count.items():
                positions.append(f"{pos}: {cnt} 个推荐产品")

            # 页面高度（判断是否长滚动页）
            try:
                height = page.evaluate("document.body.scrollHeight")
                positions.append(f"页面总高度: {height}px")
            except Exception:
                pass

        except Exception:
            pass
        return positions if positions else ["首页布局信息未能提取"]


# ============================================================
# 视频广告提取（v10 轻量实装）
# ============================================================

def extract_videos(page, app_config: AppConfig, output_dir: str = "",
                   max_videos: int = 10) -> List[VideoItem]:
    """提取页面视频广告（v10 轻量实装：poster + src 入库，不下载视频本体）。

    覆盖：
    - <video poster src> 元素（含 JS 渲染后出现的）
    - 带 video/v-cover/player 上下文的 poster 图片
    - iframe 内嵌播放器（优酷/腾讯/站内播放器）

    Returns: [VideoItem]（title/video_url/poster_path/ocr_combined 留待下游）
    """
    items: List[VideoItem] = []
    seen_urls = set()

    def _add_video(title: str, video_url: str, poster_url: str, source_tag: str):
        if not video_url and not poster_url:
            return
        key = video_url or poster_url
        if key in seen_urls:
            return
        seen_urls.add(key)
        poster_path = ""
        if poster_url:
            try:
                from urllib.parse import urljoin
                poster_abs = urljoin(page.url, poster_url)
                if output_dir:
                    os.makedirs(output_dir, exist_ok=True)
                    ext = ".jpg"
                    if re.search(r"\.(png|webp|gif)(\?|$)", poster_abs.lower()):
                        ext = "." + re.search(r"\.(png|webp|gif)", poster_abs.lower()).group(1)
                    poster_path = os.path.join(
                        output_dir, f"video_{len(items)+1:02d}_poster{ext}")
                    try:
                        resp = page.context.request.get(poster_abs, timeout=15000)
                        if resp.ok:
                            body = resp.body()
                            if len(body) > 100:
                                with open(poster_path, "wb") as f:
                                    f.write(body)
                            else:
                                poster_path = ""
                    except Exception:
                        poster_path = ""
            except Exception:
                poster_path = ""
        items.append(VideoItem(
            title=(title or "").strip(),
            video_url=video_url,
            poster_path=poster_path,
        ))

    # 1. 主文档 video 元素
    try:
        videos = page.query_selector_all("video")
        for v in videos[:max_videos]:
            try:
                poster = v.get_attribute("poster") or ""
                src = v.get_attribute("src") or ""
                if not src:
                    src = v.get_attribute("data-src") or ""
                title = v.get_attribute("title") or ""
                if not title:
                    # 邻近标题（video 父级下 .title / h2-h4）
                    title = v.evaluate(
                        """(el) => {
                            const host = el.closest('[class*=video], [class*=player], .swiper-slide, .banner') || el.parentElement;
                            if (!host) return '';
                            const t = host.querySelector('[class*=title], h2, h3, h4');
                            return t ? t.textContent.trim().slice(0, 60) : '';
                        }""")
                _add_video(title, src, poster, "video-element")
            except Exception:
                continue
    except Exception:
        pass

    # 2. poster 图片（video/v-cover/player 上下文）
    try:
        posters = page.query_selector_all(
            ".video-poster img, [class*='video'] img[src], [class*='player'] img, .v-cover img")
        for p in posters[:max_videos]:
            try:
                src = p.get_attribute("src") or p.get_attribute("data-src") or ""
                if not src:
                    continue
                title = p.get_attribute("alt") or ""
                if not title:
                    title = p.evaluate(
                        """(el) => {
                            const host = el.closest('[class*=video], [class*=player]');
                            if (!host) return '';
                            const t = host.querySelector('[class*=title], h2, h3, h4');
                            return t ? t.textContent.trim().slice(0, 60) : '';
                        }""")
                _add_video(title, "", src, "poster-img")
            except Exception:
                continue
    except Exception:
        pass

    # 3. iframe 内嵌播放器
    try:
        for fr in page.frames[1:6]:  # 跳过主 frame
            try:
                fvideos = fr.query_selector_all("video")
                for v in fvideos[:3]:
                    try:
                        poster = v.get_attribute("poster") or ""
                        src = v.get_attribute("src") or ""
                        title = v.get_attribute("title") or "iframe 视频"
                        _add_video(title, src, poster, "iframe-video")
                    except Exception:
                        continue
            except Exception:
                continue
    except Exception:
        pass

    return items[:max_videos]


# ============================================================
# 批量爬取
# ============================================================

def scrape_apps(
    app_configs: Dict[str, AppConfig],
    base_data_dir: str,
    headless: bool = True,
    delay_range: tuple = (3, 6),
    proxy: Optional[str] = None,
) -> List[ScrapeResult]:
    """批量爬取多个APP（v7.4 优化：复用浏览器实例）

    Args:
        app_configs: 要爬取的APP配置字典
        base_data_dir: data目录路径
        headless: 是否无头模式
        delay_range: APP之间的随机延时范围（秒）
        proxy: v10.2 爬取强化 B：代理地址（None 不启用）

    Returns:
        ScrapeResult 列表

    v7.4 优化：
    - 复用单个浏览器实例（原来每个 APP 都新建浏览器，启动开销巨大）
    - 每个 APP 只新建 context（隔离 cookie/session）
    - 失败时自动重建浏览器（容错）
    """
    scraper = AppScraper(headless=headless, proxy=proxy)
    results = []
    total = len(app_configs)

    # Filter out non-scrapable apps first (avoid browser launch for them)
    scrapable_configs = {k: v for k, v in app_configs.items() if v.scrapable != "none"}
    non_scrapable_configs = {k: v for k, v in app_configs.items() if v.scrapable == "none"}

    # Handle non-scrapable apps immediately (no browser needed)
    for key, app_config in non_scrapable_configs.items():
        result = ScrapeResult(
            app_key=app_config.key,
            app_name=app_config.name,
            category=app_config.category,
            url=app_config.url,
            scrapable=app_config.scrapable,
            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            notes=app_config.notes,
            error="该APP无公开Web首页，不可爬取",
            error_type="no_page",  # v10.2 爬取强化 C：提前返回分支直接带上分类
        )
        print(f"  ⏭️ {app_config.name}: 不可爬取（无公开Web首页）")
        results.append(result)

    if not scrapable_configs:
        # v10.2 爬取强化 C：全部不可爬时同样需要统一回填（当前已直接标注，此处兜底）
        for r in results:
            if not r.error_type and not r.success:
                r.error_type = classify_crawl_error(r.error)
        return results

    # Launch browser once, reuse for all apps
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        for key, app_config in scrapable_configs.items():
            results.append(ScrapeResult(
                app_key=app_config.key, app_name=app_config.name,
                category=app_config.category, url=app_config.url,
                scrapable=app_config.scrapable,
                timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                error="playwright未安装",
                error_type="playwright_missing",  # v10.2 爬取强化 C
            ))
        return results

    try:
        with sync_playwright() as pw:
            browser = None
            for i, (key, app_config) in enumerate(scrapable_configs.items()):
                print(f"\n[{i+1}/{total}] 处理 {app_config.name} ({app_config.category})")

                # Launch browser if needed (first time or after crash)
                if browser is None or not browser.is_connected():
                    try:
                        # v10.3 修复: 直接 _launch_browser——此前为拿 browser
                        # 建了完整 context（UA/stealth 初始化）又立刻 close 掉
                        browser = scraper._launch_browser(pw)
                    except Exception as e:
                        print(f"  ❌ 浏览器启动失败: {e}")
                        results.append(ScrapeResult(
                            app_key=app_config.key, app_name=app_config.name,
                            category=app_config.category, url=app_config.url,
                            scrapable=app_config.scrapable,
                            timestamp=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            error=f"浏览器启动失败: {e}",
                        ))
                        continue

                # Create a fresh context per app (isolates cookies/storage)
                result = scraper._scrape_with_browser(browser, app_config, base_data_dir)
                results.append(result)

                # Random delay between apps (use scrapable count, not total)
                if i < len(scrapable_configs) - 1:
                    delay = random.uniform(*delay_range)
                    print(f"  等待 {delay:.1f} 秒...")
                    time.sleep(delay)

            if browser and browser.is_connected():
                browser.close()

    except Exception as e:
        print(f"  ❌ 批量爬取异常: {e}")
        # Fallback: use per-app scraping for remaining
        for key, app_config in scrapable_configs.items():
            if not any(r.app_key == key for r in results):
                result = scraper.scrape(app_config, base_data_dir)
                results.append(result)

    # v10.2 爬取强化 C：统一回填错误分类（供源健康度分析聚合失败原因）
    # v10.3 修复: 只对失败源回填——此前成功源也被 classify_crawl_error(None)
    # 标成 "unknown"，污染内存对象的错误语义
    for r in results:
        if not r.success and not r.error_type:
            r.error_type = classify_crawl_error(r.error)

    return results


if __name__ == "__main__":
    # 自测：爬取天天基金
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    data_dir = os.path.join(base_dir, "data")

    app = get_app("tiantian_fund")
    scraper = AppScraper(headless=True)
    result = scraper.scrape(app, data_dir)
    print(f"\n结果: success={result.success}, 产品数={len(result.products)}, 轮播帧数={len(result.carousel_frames)}")
    if result.error:
        print(f"错误: {result.error}")
