# -*- coding: utf-8 -*-
"""
forum_collector.py - 财经论坛舆论采集器（v8，source_type="forum"）

复用 AppScraper 的反爬/导航链。产出归一化 ScrapeResult（posts 列表）。
热度指标：回复/点赞/浏览数（reply_count / like_count / view_count），
供舆情分析（post_hot_changed diff + 热帖榜）。
"""

from __future__ import annotations
import hashlib
import re
from typing import List, Optional
from urllib.parse import urljoin

from scraper import AppScraper, ScrapeResult, PostItem
from app_registry import AppConfig


def _hash_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()[:32]


def parse_count(s: str) -> int:
    """把 '1.2万' / '3456' / '3.5w' / '1,234' 解析为整数。

    纯函数，可单测。解析失败返回 0。
    """
    if not s:
        return 0
    s = s.strip().replace(",", "").replace("，", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([万亿wWkK]?)", s)
    if not m:
        return 0
    num = float(m.group(1))
    unit = m.group(2).lower()
    if unit in ("万", "w"):
        num *= 10000
    elif unit in ("亿",):
        num *= 100000000
    elif unit in ("k",):
        num *= 1000
    return int(num)


def _extract_nums(text: str) -> List[int]:
    """从文本提取所有计数（按出现顺序）"""
    nums = []
    for m in re.finditer(r"\d+(?:\.\d+)?\s*[万亿wWkK]?", text):
        nums.append(parse_count(m.group(0)))
    return nums


def extract_threads(page, config: AppConfig) -> List[dict]:
    """从论坛列表页提取帖子（标题/URL/时间/热度），纯 DOM 逻辑可单测

    Returns: [{"title", "url", "time", "reply", "like", "view", "el"}]
    """
    items: List[dict] = []
    seen = set()
    selectors = [config.list_selector, config.item_selector, "li", ".listitem"]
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
                # 若无 a，尝试 el 本身是 a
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
                nums = _extract_nums(txt)
                # 启发式分配：最后几个数通常为 回复/浏览；单数视为浏览
                reply = nums[-2] if len(nums) >= 2 else 0
                view = nums[-1] if len(nums) >= 1 else 0
                m_time = re.search(r"(\d{4}[-/]\d{1,2}[-/]\d{1,2})", txt)
                time = m_time.group(1).replace("/", "-") if m_time else ""
                items.append({
                    "title": title, "url": url, "time": time,
                    "reply": reply, "like": 0, "view": view, "el": el,
                })
            except Exception:
                continue
        if items:
            break
    return items[: config.max_items]


class ForumCollector(AppScraper):
    """财经论坛舆论采集器"""

    def scrape_forum(self, configs: List[AppConfig], data_dir: str,
                     headless: bool = True, browser=None) -> List[ScrapeResult]:
        self.headless = headless
        results: List[ScrapeResult] = []

        forum_configs = [c for c in configs if c.source_type in ("forum", "app")]

        if browser is not None:
            for config in forum_configs:
                results.append(self._scrape_one_shared(browser, config, data_dir))
            return results

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            for c in configs:
                r = ScrapeResult(app_key=c.key, app_name=c.name, category=c.category,
                                 url=c.url, scrapable=c.scrapable, source_type="forum",
                                 error="playwright 未安装", success=False)
                results.append(r)
            return results
        with sync_playwright() as p:
            for config in forum_configs:
                results.append(self._scrape_one(p, config, data_dir))
        return results

    def _scrape_one(self, p, config: AppConfig, data_dir: str) -> ScrapeResult:
        res = ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=config.url, scrapable=config.scrapable, source_type="forum",
        )
        if config.scrapable == "none":
            res.success = True
            res.notes = config.manual_hint or "该论坛需登录，走手动补充"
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
            raw = extract_threads(page, config)
            posts = [
                PostItem(
                    title=t["title"], url=t["url"], publish_time=t["time"],
                    reply_count=t["reply"], view_count=t["view"],
                    like_count=t["like"],
                    content_hash=_hash_text(t["title"] + t["url"]),
                ) for t in raw
            ]
            res.posts = posts
            res.success = True
            res.notes = f"论坛: {config.name}, 抓取 {len(posts)} 帖"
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
        """共享浏览器模式采集单个论坛（v9 优化：复用 browser，只创建 context）"""
        res = ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=config.url, scrapable=config.scrapable, source_type="forum",
        )
        if config.scrapable == "none":
            res.success = True
            res.notes = config.manual_hint or "该论坛需登录，走手动补充"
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
            raw = extract_threads(page, config)
            posts = [
                PostItem(
                    title=t["title"], url=t["url"], publish_time=t["time"],
                    reply_count=t["reply"], view_count=t["view"],
                    like_count=t["like"],
                    content_hash=_hash_text(t["title"] + t["url"]),
                ) for t in raw
            ]
            res.posts = posts
            res.success = True
            res.notes = f"论坛: {config.name}, 抓取 {len(posts)} 帖"
        except Exception as e:
            res.error = str(e)
        finally:
            if context:
                try:
                    context.close()
                except Exception:
                    pass
        return res
