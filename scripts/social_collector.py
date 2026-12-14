# -*- coding: utf-8 -*-
"""
social_collector.py - 自媒体公开部分采集器（v8 阶段2，source_type="social"）

原则：公开可爬为主 + 手动补充。
- scrapable="none" 的源（微信/抖音/快手/小红书/视频号）走 manual_hint 占位。
- 公开可爬的源（B站 space/美篇）爬列表 → 产出归一化 ScrapeResult。

阶段2 将扩展视频深度采集。
"""

from __future__ import annotations
import hashlib
import re
from typing import List
from urllib.parse import urljoin

from scraper import AppScraper, ScrapeResult, NewsItem
from app_registry import AppConfig


def _hash_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()[:32]


def extract_public_items(page, config: AppConfig) -> List[dict]:
    """从公开列表页提取内容 item（标题/URL/时间），纯 DOM 逻辑可单测"""
    items: List[dict] = []
    seen = set()
    selectors = [config.list_selector, config.item_selector, "li", ".card", "article"]
    selectors = [s for s in selectors if s]
    for sel in selectors:
        try:
            els = page.query_selector_all(sel)
        except Exception:
            continue
        if not els:
            continue
        for el in els:
            try:
                a = el.query_selector("a")
                if a is None:
                    try:
                        if el.evaluate("e => e.tagName === 'A'"):
                            a = el
                    except Exception:
                        a = None
                if a is None:
                    continue
                title = (a.inner_text() or "").strip()
                if len(title) < 4:
                    continue
                href = a.get_attribute("href") or ""
                url = urljoin(config.url, href)
                key = _hash_text(title + url)
                if key in seen:
                    continue
                seen.add(key)
                txt = (el.inner_text() or "")
                m = re.search(r"(\d{4}[-/]\d{1,2}[-/]\d{1,2})", txt)
                time = m.group(1).replace("/", "-") if m else ""
                items.append({"title": title, "url": url, "time": time, "el": el})
            except Exception:
                continue
        if items:
            break
    return items[: config.max_items]


class SocialCollector(AppScraper):
    """自媒体公开部分采集器（阶段2）"""

    def scrape_social(self, configs: List[AppConfig], data_dir: str,
                      headless: bool = True, browser=None) -> List[ScrapeResult]:
        self.headless = headless
        results: List[ScrapeResult] = []

        social_configs = [c for c in configs if c.source_type in ("social", "app")]

        if browser is not None:
            for config in social_configs:
                results.append(self._scrape_one_shared(browser, config, data_dir))
            return results

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            for c in configs:
                results.append(self._error_result(c, "playwright 未安装"))
            return results
        with sync_playwright() as p:
            for config in social_configs:
                results.append(self._scrape_one(p, config, data_dir))
        return results

    def _scrape_one(self, p, config: AppConfig, data_dir: str) -> ScrapeResult:
        res = ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=config.url, scrapable=config.scrapable, source_type="social",
        )
        if config.scrapable == "none":
            res.success = True
            res.notes = config.manual_hint or "该平台需登录，走手动补充"
            return res
        try:
            browser, context = self._create_browser_context(p, config)
        except Exception as e:
            res.error = str(e)
            return res
        try:
            page = context.new_page()
            self._setup_resource_blocking(page)
            ok = self._navigate_with_retry(page, config.url, config)
            if not ok:
                anti = self._detect_anticrawl(page)
                res.error = f"导航失败: {anti or '未知'}"
                return res
            self._dismiss_popups(page)
            raw = extract_public_items(page, config)
            news_items = [
                NewsItem(title=t["title"], url=t["url"], publish_time=t["time"],
                         content_hash=_hash_text(t["title"] + t["url"]))
                for t in raw
            ]
            res.news = news_items
            res.success = True
            res.notes = f"自媒体: {config.name}, 抓取 {len(news_items)} 条公开内容"
        except Exception as e:
            res.error = str(e)
        finally:
            try:
                context.close()
            except Exception:
                pass
            try:
                browser.close()
            except Exception:
                pass
        return res

    def _scrape_one_shared(self, browser, config: AppConfig, data_dir: str) -> ScrapeResult:
        """共享浏览器模式采集单个自媒体（v9 优化：复用 browser，只创建 context）"""
        res = ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=config.url, scrapable=config.scrapable, source_type="social",
        )
        if config.scrapable == "none":
            res.success = True
            res.notes = config.manual_hint or "该平台需登录，走手动补充"
            return res
        context = None
        try:
            from scraper import MOBILE_VIEWPORT, DESKTOP_VIEWPORT, COMMON_HEADERS, pick_user_agent
            ua = pick_user_agent(config.ua_type)  # v10.2 爬取强化 A：UA 池轮换
            viewport = MOBILE_VIEWPORT if config.ua_type == "mobile" else DESKTOP_VIEWPORT
            context = browser.new_context(
                user_agent=ua, viewport=viewport, locale="zh-CN",
                timezone_id="Asia/Shanghai", extra_http_headers=COMMON_HEADERS,
                ignore_https_errors=True,
            )
            try:
                from playwright_stealth import Stealth
                stealth = Stealth()
                if hasattr(stealth, "apply_stealth_sync"):
                    stealth.apply_stealth_sync(context)
            except Exception:
                pass

            page = context.new_page()
            self._setup_resource_blocking(page)
            ok = self._navigate_with_retry(page, config.url, config)
            if not ok:
                anti = self._detect_anticrawl(page)
                res.error = f"导航失败: {anti or '未知'}"
                return res
            self._dismiss_popups(page)
            raw = extract_public_items(page, config)
            news_items = [
                NewsItem(title=t["title"], url=t["url"], publish_time=t["time"],
                         content_hash=_hash_text(t["title"] + t["url"]))
                for t in raw
            ]
            res.news = news_items
            res.success = True
            res.notes = f"自媒体: {config.name}, 抓取 {len(news_items)} 条公开内容"
        except Exception as e:
            res.error = str(e)
        finally:
            if context:
                try:
                    context.close()
                except Exception:
                    pass
        return res

    def _error_result(self, config: AppConfig, msg: str) -> ScrapeResult:
        return ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=config.url, scrapable=config.scrapable, source_type="social",
            error=msg, success=False,
        )
