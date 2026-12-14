# -*- coding: utf-8 -*-
"""
news_collector.py - 财经媒体新闻采集器（v8，source_type="media"）

复用 AppScraper 的反爬/导航链（组合而非复制）：
  _create_browser_context / _navigate_with_retry / _detect_anticrawl / _dismiss_popups

流程：列表页提取文章 item（标题+URL+时间）→ 逐篇进详情页提取正文摘要。
产出归一化 ScrapeResult（news 列表），下游与 app 类共用 OCR/存储/diff/报告管线。
"""

from __future__ import annotations
import hashlib
import re
from typing import List, Optional
from urllib.parse import urljoin, urlparse

from scraper import AppScraper, ScrapeResult, NewsItem
from app_registry import AppConfig


def _hash_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()[:32]


def _clean_title(s: str) -> str:
    """清洗标题：去空白/标签/多余分隔"""
    s = (s or "").strip()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"\[.{0,20}\]", "", s).strip()  # 去 [公告] 前缀括号
    return s


def _parse_date(text: str) -> str:
    """从文本中抽取时间（尽力而为，失败返回空串）"""
    if not text:
        return ""
    m = re.search(r"(\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[日]?(?:\s+\d{1,2}:\d{2})?)", text)
    if not m:
        return ""
    raw = m.group(1)
    return raw.replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-")


def extract_article_items(page, config: AppConfig) -> List[dict]:
    """从列表页提取文章 item 列表（纯 DOM 逻辑，可单测）

    Returns: [{"title", "url", "time", "el"}]
    """
    items: List[dict] = []
    seen = set()
    selectors = [config.list_selector, config.item_selector]
    selectors = [s for s in selectors if s]
    if not selectors:
        selectors = ["li a", "ul li a"]  # 兜底

    for sel in selectors:
        try:
            els = page.query_selector_all(sel)
        except Exception:
            continue
        if not els:
            continue
        for el in els:
            try:
                # 若选择器命中外层容器，取内部 a
                is_a_tag = el.evaluate("el => el.tagName === 'A'") if hasattr(el, 'evaluate') else False
                a = el if is_a_tag else el.query_selector("a")
                if a is None:
                    continue
                title = a.inner_text().strip() if a else ""
                if len(title) < 4:
                    continue
                href = a.get_attribute("href") or ""
                if not href:
                    continue
                url = urljoin(config.url, href)
                # 去重（标题+URL）
                key = _hash_text(title + url)
                if key in seen:
                    continue
                seen.add(key)
                # 时间：从 el 内文本找
                date_text = el.inner_text() or ""
                pub_time = _parse_date(date_text)
                items.append({"title": _clean_title(title), "url": url, "time": pub_time, "el": el})
            except Exception:
                continue
        if items:
            break  # 第一个命中选择器组成功即止
    return items[: config.max_items]


def extract_article_body(page, config: AppConfig) -> str:
    """从详情页提取正文摘要（取前 N 字符）"""
    selectors = [config.content_selector, ".content", "#Content", ".article",
                 ".detail-content", "#artibody", ".article-content"]
    selectors = [s for s in selectors if s]
    for sel in selectors:
        try:
            el = page.query_selector(sel)
            if el:
                text = (el.inner_text() or "").strip()
                if len(text) > 20:
                    return text[:500]
        except Exception:
            continue
    # 兜底：整页正文
    try:
        body = (page.inner_text("body") or "").strip()
        return body[:500]
    except Exception:
        return ""


class NewsCollector(AppScraper):
    """财经媒体新闻采集器"""

    def scrape_media(self, configs: List[AppConfig], data_dir: str,
                     headless: bool = True, browser=None) -> List[ScrapeResult]:
        """批量采集媒体列表，返回归一化结果列表

        Args:
            browser: 可选，共享的 Playwright Browser 实例（v9 优化）
        """
        self.headless = headless
        results: List[ScrapeResult] = []

        media_configs = [c for c in configs if c.source_type in ("media", "app")]

        if browser is not None:
            # 共享浏览器模式（v9 优化）
            for config in media_configs:
                results.append(self._scrape_one_shared(browser, config, data_dir))
            return results

        # 独立浏览器模式（向后兼容）
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            for c in configs:
                results.append(self._error_result(c, "playwright 未安装"))
            return results

        with sync_playwright() as p:
            for config in media_configs:
                results.append(self._scrape_one(p, config, data_dir))
        return results

    def _scrape_one(self, p, config: AppConfig, data_dir: str) -> ScrapeResult:
        res = ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=config.url, scrapable=config.scrapable, source_type="media",
            timestamp="",
        )
        if config.scrapable == "none":
            res.success = True  # manual_hint 占位
            res.notes = config.manual_hint or "该媒体需登录，走手动补充"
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
            # 提取列表
            raw_items = extract_article_items(page, config)
            news_items: List[NewsItem] = []
            for it in raw_items:
                title = it["title"]
                url = it["url"]
                summary = ""
                author = ""
                # 进详情页抓摘要（受 max_items 限制）
                try:
                    ok2 = self._navigate_with_retry(page, url, config)
                    if ok2:
                        self._dismiss_popups(page)
                        summary = extract_article_body(page, config)
                        # 详情页时间/作者
                        for sel in [config.date_selector, ".source", ".author"]:
                            if sel:
                                try:
                                    el = page.query_selector(sel)
                                    if el:
                                        author = el.inner_text().strip()[:50]
                                        break
                                except Exception:
                                    pass
                except Exception:
                    pass
                news_items.append(NewsItem(
                    title=title, url=url, publish_time=it["time"] or "",
                    summary=summary, author=author,
                    content_hash=_hash_text(title + summary),
                ))
            res.news = news_items
            res.success = True
            res.notes = f"媒体: {config.name}, 抓取 {len(news_items)} 篇"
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
        """共享浏览器模式采集单个媒体（v9 优化：复用 browser，只创建 context）"""
        res = ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=config.url, scrapable=config.scrapable, source_type="media",
            timestamp="",
        )
        if config.scrapable == "none":
            res.success = True
            res.notes = config.manual_hint or "该媒体需登录，走手动补充"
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
            raw_items = extract_article_items(page, config)
            news_items: List[NewsItem] = []
            for it in raw_items:
                title = it["title"]
                url = it["url"]
                summary = ""
                author = ""
                try:
                    ok2 = self._navigate_with_retry(page, url, config)
                    if ok2:
                        self._dismiss_popups(page)
                        summary = extract_article_body(page, config)
                        for sel in [config.date_selector, ".source", ".author"]:
                            if sel:
                                try:
                                    el = page.query_selector(sel)
                                    if el:
                                        author = el.inner_text().strip()[:50]
                                        break
                                except Exception:
                                    pass
                except Exception:
                    pass
                news_items.append(NewsItem(
                    title=title, url=url, publish_time=it["time"] or "",
                    summary=summary, author=author,
                    content_hash=_hash_text(title + summary),
                ))
            res.news = news_items
            res.success = True
            res.notes = f"媒体: {config.name}, 抓取 {len(news_items)} 篇"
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
        res = ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=config.url, scrapable=config.scrapable, source_type="media",
            error=msg, success=False,
        )
        return res
