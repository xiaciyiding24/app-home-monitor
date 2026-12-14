# -*- coding: utf-8 -*-
"""
website_collector.py - 金融机构官网深爬采集器（v10）

覆盖：官网 banner 广告图（复用 carousel_extractor）+ 文字广告（TextAd）
      + 产品 + 页面模块 + 公告/资讯页（复用 pages 字段深爬）+ 视频广告。

v10 强化：
- 文字广告接入 ad_fetcher_enhance 158 词库（替换 25 词旧表）+ 广告强度分/意图
- 合并 _scrape_one / _scrape_one_shared 双拷贝（统一为 _scrape_impl）
- text_ads 跨页去重（此前每页 seen 新建，跨页重复广告不消重）
- 短文本白名单过滤（"查看更多/了解详情"类噪音）
- 视频广告轻量提取（复用 scraper.extract_videos）

复用 AppScraper 的反爬/导航链 + carousel_extractor 的轮播提取 + 页面模块提取。
产出归一化 ScrapeResult，下游与 app 类共用管线。
"""

from __future__ import annotations
import hashlib
import re
from typing import List, Optional
from urllib.parse import urljoin

from scraper import AppScraper, ScrapeResult, CarouselFrame, TextAd, extract_videos
from app_registry import AppConfig, get_source_url, expand_app_pages

# v10: 短文本白名单（无关键词但明确的广告/引导文案，过滤"查看更多"类噪音）
_SHORT_TEXT_WHITELIST = [
    "立即参与", "马上抢", "立即领取", "了解更多", "查看详情", "立即购买",
    "立即申请", "立即开户", "免费领取", "限时抢购", "抢购", "去看看",
    "新人专享", "新客专享", "专属福利", "活动详情",
]


def _hash_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()[:32]


def extract_text_ads(page, config: AppConfig, seen: Optional[set] = None) -> List[TextAd]:
    """从页面提取文字广告（v10: 158 词库 + 强度分 + 意图 + 跨页去重）

    纯 DOM 逻辑，可单测。返回 [TextAd]。
    """
    from ad_fetcher_enhance import is_ad_text, extract_ad_score, classify_ad_intent
    ads: List[TextAd] = []
    seen = seen if seen is not None else set()
    # 候选容器：广告语通常出现在带 promo/activity/banner/tips 等 class 的节点
    container_selectors = [
        "a[class*='promo']", "a[class*='activity']", "a[class*='banner']",
        "[class*='promo'] a", "[class*='activity'] a", "[class*='ad'] a",
        "[class*='hot'] a", "[class*='focus'] a", "[class*='notice'] a",
        ".banner a", ".swiper-slide a",
    ]
    for sel in container_selectors:
        try:
            els = page.query_selector_all(sel)
        except Exception:
            continue
        if not els:
            continue
        for el in els:
            try:
                text = (el.inner_text() or "").strip().replace("\n", " ")
                text = re.sub(r"\s+", " ", text)
                if len(text) < 4 or len(text) > 120:
                    continue
                # v10: 158 词库判定；短文本走白名单（"查看更多"类噪音过滤）
                if not is_ad_text(text):
                    if len(text) > 20 or not any(w in text for w in _SHORT_TEXT_WHITELIST):
                        continue
                href = el.get_attribute("href") or ""
                url = urljoin(config.url, href) if href else ""
                key = _hash_text(text + url)
                if key in seen:
                    continue
                seen.add(key)
                intent, _ = classify_ad_intent(text)
                ads.append(TextAd(
                    ad_text=text, link_url=url, content_hash=key,
                    ad_score=extract_ad_score(text),
                    ad_intent=intent,
                ))
            except Exception:
                continue
    return ads[: config.max_items]


class WebsiteCollector(AppScraper):
    """金融机构官网深爬采集器"""

    def scrape_websites(self, configs: List[AppConfig], data_dir: str,
                        headless: bool = True, browser=None) -> List[ScrapeResult]:
        self.headless = headless
        results: List[ScrapeResult] = []

        web_configs = [c for c in configs if c.source_type in ("website", "app")]

        if browser is not None:
            # 共享浏览器模式（v9 优化）
            for config in web_configs:
                results.append(self._scrape_impl(browser, config, data_dir))
            return results

        # 独立浏览器模式（向后兼容）
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            for c in configs:
                results.append(self._error_result(c, "playwright 未安装"))
            return results

        with sync_playwright() as p:
            for config in web_configs:
                browser, context = self._create_browser_context(p, config)
                results.append(self._scrape_impl(browser, config, data_dir, context))
                try:
                    context.close()
                except Exception:
                    pass
                try:
                    browser.close()
                except Exception:
                    pass
        return results

    def _scrape_impl(self, browser, config: AppConfig, data_dir: str,
                     context=None) -> ScrapeResult:
        """v10: 统一采集实现（合并原 _scrape_one / _scrape_one_shared 双拷贝）。

        browser: 已启动的 Playwright Browser（共享模式传入；独立模式由调用方创建 context）
        context: 可选 — 传入时复用；否则用 browser.new_context 新建
        """
        url = get_source_url(config)
        res = ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=url, scrapable=config.scrapable, source_type="website",
        )
        if config.scrapable == "none":
            res.success = True
            res.notes = config.manual_hint or "该官网需登录，走手动补充"
            return res
        close_ctx = False
        page = None
        try:
            if context is None:
                from scraper import MOBILE_VIEWPORT, DESKTOP_VIEWPORT, COMMON_HEADERS, pick_user_agent
                ua = pick_user_agent(config.ua_type)  # v10.2 爬取强化 A：UA 池轮换
                viewport = MOBILE_VIEWPORT if config.ua_type == "mobile" else DESKTOP_VIEWPORT
                context = browser.new_context(
                    user_agent=ua, viewport=viewport, locale="zh-CN",
                    timezone_id="Asia/Shanghai", extra_http_headers=COMMON_HEADERS,
                    ignore_https_errors=True,
                )
                close_ctx = True
                try:
                    from playwright_stealth import Stealth
                    stealth = Stealth()
                    if hasattr(stealth, "apply_stealth_sync"):
                        stealth.apply_stealth_sync(context)
                except Exception:
                    pass

            page = context.new_page()
            self._setup_resource_blocking(page)
            from carousel_extractor import extract_carousel_frames
            from page_module_extractor import extract_modules_safe
            urls = expand_app_pages(config)
            frame_index_offset = 0
            text_ad_seen: set = set()  # v10: 跨页去重
            for idx, page_url in enumerate(urls):
                ok = self._navigate_with_retry(page, page_url, config)
                if not ok:
                    anti = self._detect_anticrawl(page)
                    res.notes += f"[页{idx}导航失败:{anti or '未知'}]"
                    continue
                self._dismiss_popups(page)
                # 轮播 banner（仅首页 / 全部页）
                if idx == 0 or config.scrapable == "full":
                    carousel_dir = f"{data_dir}/carousel_images/{config.name}"
                    try:
                        frames = extract_carousel_frames(page, config, carousel_dir, context)
                        for f in frames:
                            f.frame_index += frame_index_offset
                        res.carousel_frames.extend(frames)
                        frame_index_offset = len(res.carousel_frames)
                    except Exception as e:
                        res.notes += f"[轮播失败:{e}]"
                # 文字广告（v10: 跨页去重 + 强度分/意图）
                try:
                    ads = extract_text_ads(page, config, seen=text_ad_seen)
                    res.text_ads.extend(ads)
                except Exception:
                    pass
                # 产品（复用 AppScraper._extract_products）
                try:
                    products = self._extract_products(page, config)
                    res.products.extend(products)
                except Exception:
                    pass
                # 页面模块
                try:
                    modules = extract_modules_safe(page, config.key)
                    res.page_modules.extend(modules)
                except Exception:
                    pass
                # v10: 视频广告
                try:
                    videos = extract_videos(
                        page, config,
                        output_dir=f"{data_dir}/carousel_images/{config.name}/videos")
                    res.videos.extend(videos)
                except Exception:
                    pass
                # 截图（首页）
                if idx == 0:
                    try:
                        res.screenshot_path = self._take_screenshot(
                            page, config.key, f"{data_dir}/screenshots")
                    except Exception:
                        pass
            res.success = True
            res.notes += f" 官网: {config.name}, 轮播{len(res.carousel_frames)}帧, 文字广告{len(res.text_ads)}条, 视频{len(res.videos)}个"
        except Exception as e:
            res.error = str(e)
        finally:
            if close_ctx and context:
                try:
                    context.close()
                except Exception:
                    pass
            if page is not None:
                try:
                    page.close()
                except Exception:
                    pass
        return res

    def _error_result(self, config: AppConfig, msg: str) -> ScrapeResult:
        return ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=get_source_url(config), scrapable=config.scrapable,
            source_type="website", error=msg, success=False,
        )
