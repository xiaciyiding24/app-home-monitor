# -*- coding: utf-8 -*-
"""
search_collector.py - 定向搜索采集器（v10.5 新增，--search 模式）

v10.4 及之前，媒体/论坛/自媒体注册表里 19+ 条源的 search_url 模板
（"供按机构名检索"）是零调用死代码。本模块复活该能力：按关键词在每个
站点执行一次站内搜索，采集命中结果（新闻标题/帖子+热度），用于
"某机构在全网被提及多少"的定向监控。

复用既有能力（组合而非复制）：
  - AppScraper 反爬/导航链（_navigate_with_retry/_detect_anticrawl/_dismiss_popups）
  - news_collector.extract_article_items（媒体搜索结果列表提取）
  - forum_collector.extract_threads（论坛搜索结果列表提取）

设计原则：
  - 每源独立 try/except，单源失败不阻断其他源（fail-open）
  - 默认模式不进详情页（只取列表页标题/时间/热度），保证 24 源分钟级跑完
  - v10.6 新增 --search-deep：对每源 top-N 结果进详情页抓正文（article body / post content）
  - 无 search_url 的源静默跳过并在结果中标注
"""

from __future__ import annotations
from typing import List, Optional
from urllib.parse import quote

from scraper import AppScraper, ScrapeResult, NewsItem, PostItem, pick_user_agent
from app_registry import AppConfig

# 支持定向搜索的数据源类型
SEARCH_SOURCE_TYPES = ("media", "forum", "social")


def build_search_url(config: AppConfig, keyword: str) -> str:
    """把关键词填入源的 search_url 模板（{} 占位）。

    无模板返回空串；关键词做 URL 编码防特殊字符破坏链接。
    """
    tpl = (getattr(config, "search_url", "") or "").strip()
    if not tpl or "{}" not in tpl:
        return ""
    return tpl.replace("{}", quote(keyword))


def pick_search_sources(configs: List[AppConfig]) -> List[AppConfig]:
    """筛出支持定向搜索的源（类型命中 + 有 search_url 模板）"""
    out = []
    for c in configs:
        if c.source_type not in SEARCH_SOURCE_TYPES:
            continue
        if "{}" not in (c.search_url or ""):
            continue
        out.append(c)
    return out


class SearchCollector(AppScraper):
    """定向搜索采集器：站内搜索关键词 → 提取结果列表"""

    def _scrape_one_shared(self, browser, config: AppConfig, keyword: str) -> ScrapeResult:
        """共享浏览器模式采集单源搜索结果（复用 forum/news 采集器的 context 配方）"""
        res = ScrapeResult(
            app_key=config.key, app_name=config.name, category=config.category,
            url=config.url, scrapable=config.scrapable, source_type=config.source_type,
            timestamp="",
        )
        search_url = build_search_url(config, keyword)
        if not search_url:
            res.success = True
            res.notes = f"源无 search_url 模板，跳过定向搜索"
            return res
        context = None
        try:
            from scraper import MOBILE_VIEWPORT, DESKTOP_VIEWPORT, COMMON_HEADERS
            ua = pick_user_agent(config.ua_type)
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
            ok = self._navigate_with_retry(page, search_url, config)
            if not ok:
                anti = self._detect_anticrawl(page)
                res.error = f"搜索页导航失败: {anti or '未知'}"
                return res
            self._dismiss_popups(page)

            if config.source_type == "media":
                from news_collector import extract_article_items, _hash_text
                raw_items = extract_article_items(page, config)
                res.news = [
                    NewsItem(
                        title=it["title"], url=it["url"],
                        publish_time=it["time"] or "",
                        content_hash=_hash_text(it["title"] + it["url"]),
                        tags=f"search:{keyword}",
                    ) for it in raw_items
                ]
                res.notes = f"定向搜索『{keyword}』: {len(res.news)} 篇（仅列表页）"
            else:  # forum / social
                from forum_collector import extract_threads, _hash_text
                raw = extract_threads(page, config)
                res.posts = [
                    PostItem(
                        title=t["title"], url=t["url"], publish_time=t["time"],
                        reply_count=t["reply"], view_count=t["view"],
                        like_count=t["like"],
                        content_hash=_hash_text(t["title"] + t["url"]),
                    ) for t in raw
                ]
                res.notes = f"定向搜索『{keyword}』: {len(res.posts)} 帖（仅列表页）"
            res.success = True
        except Exception as e:
            res.error = str(e)
        finally:
            if context:
                try:
                    context.close()
                except Exception:
                    pass
        return res

    def _fetch_detail_content(self, browser, url: str, source_type: str,
                               timeout: int = 15000) -> str:
        """v10.6: 进详情页抓正文（新闻=article body, 帖子=post content）。

        多策略降级：
          1. 优先 <article> / .article-content / .post-content 等语义选择器
          2. fallback 最大文本块（innerText 最长的 <div>）
        返回正文文本（截断至 2000 字），失败返回空串。
        """
        context = None
        try:
            from scraper import MOBILE_VIEWPORT, COMMON_HEADERS, pick_user_agent
            ua = pick_user_agent("mobile")
            context = browser.new_context(
                user_agent=ua, viewport=MOBILE_VIEWPORT, locale="zh-CN",
                timezone_id="Asia/Shanghai", extra_http_headers=COMMON_HEADERS,
                ignore_https_errors=True,
            )
            page = context.new_page()
            self._setup_resource_blocking(page)
            page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            try:
                page.wait_for_load_state("networkidle", timeout=5000)
            except Exception:
                pass
            self._dismiss_popups(page)

            # 策略1：语义选择器
            selectors = [
                "article", ".article-content", ".post-content", ".article-body",
                ".content-article", ".news-content", ".detail-content",
                "#article-content", "#post-content", ".thread-content",
                ".topic-content", ".rich-text",
            ]
            for sel in selectors:
                try:
                    el = page.query_selector(sel)
                    if el:
                        text = (el.inner_text() or "").strip()
                        if len(text) > 50:
                            return text[:2000]
                except Exception:
                    continue

            # 策略2：最大文本块
            try:
                divs = page.query_selector_all("div, section")
                best = ""
                for d in divs[:30]:  # 限制扫描量
                    try:
                        t = (d.inner_text() or "").strip()
                        if len(t) > len(best) and len(t) > 100:
                            best = t
                    except Exception:
                        continue
                return best[:2000]
            except Exception:
                return ""
        except Exception:
            return ""
        finally:
            if context:
                try:
                    context.close()
                except Exception:
                    pass

    def search_sources(self, configs: List[AppConfig], keyword: str,
                       data_dir: str, headless: bool = True,
                       proxy: str = None, deep: bool = False,
                       deep_top_n: int = 3) -> List[ScrapeResult]:
        """定向搜索入口：启动一次浏览器，逐源采集（单源失败不阻断）

        v10.6: deep=True 时，对每源 top-N 结果进详情页抓正文（article body / post content）。
        """
        self.headless = headless
        self.proxy = proxy
        targets = pick_search_sources(configs)
        results: List[ScrapeResult] = []
        if not keyword or not keyword.strip():
            return results
        if not targets:
            return results

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            for c in targets:
                results.append(ScrapeResult(
                    app_key=c.key, app_name=c.name, category=c.category,
                    url=c.url, scrapable=c.scrapable, source_type=c.source_type,
                    error="playwright 未安装", success=False,
                ))
            return results

        from scraper import build_proxy_options
        with sync_playwright() as p:
            launch_kwargs = {"headless": headless}
            proxy_dict = build_proxy_options(proxy)
            if proxy_dict:
                launch_kwargs["proxy"] = proxy_dict
                print(f"  🌐 搜索采集启用代理: {proxy_dict['server']}")
            browser = None
            try:
                browser = p.chromium.launch(**launch_kwargs)
            except Exception as e:
                for c in targets:
                    results.append(ScrapeResult(
                        app_key=c.key, app_name=c.name, category=c.category,
                        url=c.url, scrapable=c.scrapable, source_type=c.source_type,
                        error=f"浏览器启动失败: {e}", success=False,
                    ))
                return results
            try:
                for cfg in targets:
                    print(f"  🔍 [{cfg.name}] 搜索『{keyword}』...")
                    r = self._scrape_one_shared(browser, cfg, keyword)
                    results.append(r)
                    if r.success:
                        print(f"     ✅ {r.notes}")
                        # v10.6 深度抓取：进详情页抓正文
                        if deep and r.success:
                            items = r.news or r.posts or []
                            for item in items[:deep_top_n]:
                                detail_url = getattr(item, "url", "") or ""
                                if not detail_url:
                                    continue
                                content = self._fetch_detail_content(
                                    browser, detail_url, cfg.source_type)
                                if content:
                                    if hasattr(item, "content"):
                                        item.content = content
                                    elif hasattr(item, "summary"):
                                        item.summary = content[:500]
                            if items:
                                n_filled = sum(
                                    1 for it in items[:deep_top_n]
                                    if (getattr(it, "content", None) or
                                        getattr(it, "summary", None) or ""))
                                print(f"     📄 深度抓取: {n_filled}/{min(len(items), deep_top_n)} 篇正文")
                    else:
                        print(f"     ⚠️ 失败: {r.error}")
            finally:
                if browser and browser.is_connected():
                    try:
                        browser.close()
                    except Exception:
                        pass
        return results


def search_collect(configs: List[AppConfig], keyword: str, data_dir: str,
                   headless: bool = True, proxy: str = None,
                   deep: bool = False, deep_top_n: int = 3) -> List[ScrapeResult]:
    """模块级便捷入口（供 run.py --search 模式调用）

    v10.6: deep=True 进详情页抓正文，deep_top_n 控制每源抓取条数。
    """
    return SearchCollector(headless=headless, proxy=proxy).search_sources(
        configs, keyword, data_dir, headless=headless, proxy=proxy,
        deep=deep, deep_top_n=deep_top_n)
