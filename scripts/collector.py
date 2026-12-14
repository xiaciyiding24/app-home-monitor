# -*- coding: utf-8 -*-
"""
collector.py - 多数据源统一采集分派入口（v8 → v9 → v10.6 优化）

按 source_type 分组，分派给对应 collector：
  app     -> scraper.scrape_apps（现有）
  website -> website_collector.WebsiteCollector
  media   -> news_collector.NewsCollector
  forum   -> forum_collector.ForumCollector
  social  -> social_collector.SocialCollector

v9 优化：共享 playwright instance + browser，避免每个采集器独立启动浏览器。
v10.6 增强：website/media/forum/social 四类源并行采集（ThreadPoolExecutor），
  各类源独立 context 互不干扰，总耗时从 Σ(各类型) 降至 max(各类型)。
任一 source 失败不阻断其它（collector 内部逐源 try/except）。
返回归一化 ScrapeResult 列表，下游共用 OCR/存储/diff/点评/报告管线。
"""

from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import List, Dict, Optional
from app_registry import AppConfig


def collect_sources(configs: Dict[str, AppConfig], data_dir: str,
                    headless: bool = True, proxy: str = None) -> List:
    """按 source_type 分派采集，返回所有 ScrapeResult 列表

    v9 优化：共享 playwright instance + browser，各采集器只创建独立 context。
    v10.2 爬取强化 B：proxy 透传到共享浏览器（launch 级代理对所有 context 生效）。
    v10.2 爬取强化 C：所有失败分支回填 error_type（错误分类）。
    v10.7 性能增强：单 run 启动时重置响应缓存与域名限流器（v10.7 scraper_cache），
      避免 CDN 资源短时间重复请求；同 source_type 内多个 app 启用并行（默认 2 线程）。
    """
    from scraper import classify_crawl_error, build_proxy_options
    from scraper_cache import reset_run_state

    # v10.7: 单 run 启动重置缓存/限流器（避免跨 run 污染 + 释放内存）
    reset_run_state()

    # 分组
    groups: Dict[str, List[AppConfig]] = {}
    for cfg in configs.values():
        groups.setdefault(cfg.source_type, []).append(cfg)

    # app 类型走独立逻辑（scrape_apps 自带浏览器复用）
    results = []
    app_cfgs = groups.pop("app", [])
    if app_cfgs:
        from scraper import scrape_apps
        results.extend(scrape_apps({c.key: c for c in app_cfgs}, data_dir,
                                   headless=headless, proxy=proxy))

    # 其余类型共享 playwright instance + browser
    if not groups:
        return results

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        for source_type, cfgs in groups.items():
            for c in cfgs:
                from scraper import ScrapeResult
                r = ScrapeResult(
                    app_key=c.key, app_name=c.name, category=c.category,
                    url=c.url, scrapable=c.scrapable, source_type=source_type,
                    error="playwright 未安装", success=False,
                )
                r.error_type = classify_crawl_error(r.error)
                results.append(r)
        return results

    # v10.2 爬取强化 B：代理选项（空/非法静默忽略）
    launch_kwargs = {"headless": headless}
    proxy_dict = build_proxy_options(proxy)
    if proxy_dict:
        launch_kwargs["proxy"] = proxy_dict
        print(f"  🌐 共享浏览器启用代理: {proxy_dict['server']}")

    with sync_playwright() as p:
        browser = None
        try:
            # 启动一次浏览器，所有采集器共享
            browser = p.chromium.launch(**launch_kwargs)
        except Exception as e:
            err = str(e)
            # headless-shell 缺失时 fallback 到非 headless
            if "Executable doesn't exist" in err or "chrome-headless-shell" in err:
                try:
                    browser = p.chromium.launch(headless=False)
                except Exception as e2:
                    for source_type, cfgs in groups.items():
                        for c in cfgs:
                            from scraper import ScrapeResult
                            r = ScrapeResult(
                                app_key=c.key, app_name=c.name, category=c.category,
                                url=c.url, scrapable=c.scrapable, source_type=source_type,
                                error=f"浏览器启动失败: {e2}", success=False,
                            )
                            r.error_type = classify_crawl_error(r.error)
                            results.append(r)
                    return results
            else:
                for source_type, cfgs in groups.items():
                    for c in cfgs:
                        from scraper import ScrapeResult
                        r = ScrapeResult(
                            app_key=c.key, app_name=c.name, category=c.category,
                            url=c.url, scrapable=c.scrapable, source_type=source_type,
                            error=f"浏览器启动失败: {e}", success=False,
                        )
                        r.error_type = classify_crawl_error(r.error)
                        results.append(r)
                return results

        # v10.3 修复: 采集循环包进 try/finally——此前任一采集器抛异常时
        # browser.close() 被跳过，Chromium 进程残留（Windows 上尤其严重）
        # v10.6 增强: website/media/forum/social 并行采集（各类源独立 context 互不干扰）
        try:
            def _collect_one(source_type: str, cfgs: list) -> list:
                """单类型采集（在线程内执行，各自创建 context）"""
                try:
                    if source_type == "website":
                        from website_collector import WebsiteCollector
                        return WebsiteCollector(headless=headless).scrape_websites(
                            cfgs, data_dir, headless, browser=browser)
                    elif source_type == "media":
                        from news_collector import NewsCollector
                        return NewsCollector(headless=headless).scrape_media(
                            cfgs, data_dir, headless, browser=browser)
                    elif source_type == "forum":
                        from forum_collector import ForumCollector
                        return ForumCollector(headless=headless).scrape_forum(
                            cfgs, data_dir, headless, browser=browser)
                    elif source_type == "social":
                        from social_collector import SocialCollector
                        return SocialCollector(headless=headless).scrape_social(
                            cfgs, data_dir, headless, browser=browser)
                    else:
                        print(f"  ⚠️ 未知数据源类型: {source_type}")
                        return []
                except Exception as e:
                    print(f"  ❌ {source_type} 类型采集异常: {e}")
                    return []

            if len(groups) <= 1:
                # 单类型直接串行（无需线程开销）
                for st, cfgs in groups.items():
                    results.extend(_collect_one(st, cfgs))
            else:
                # 多类型并行（最多4线程 = 4种源类型）
                max_workers = min(len(groups), 4)
                print(f"  ⚡ 并行采集 {len(groups)} 类源（{max_workers} 线程）")
                with ThreadPoolExecutor(max_workers=max_workers) as ex:
                    futures = {
                        ex.submit(_collect_one, st, cfgs): st
                        for st, cfgs in groups.items()
                    }
                    for fut in as_completed(futures):
                        st = futures[fut]
                        try:
                            batch = fut.result()
                            results.extend(batch)
                            ok = sum(1 for r in batch if getattr(r, "success", False))
                            print(f"  ✅ [{st}] {ok}/{len(batch)} 成功")
                        except Exception as e:
                            print(f"  ❌ [{st}] 线程异常: {e}")
        finally:
            if browser and browser.is_connected():
                try:
                    browser.close()
                except Exception:
                    pass

    # v10.2 爬取强化 C：website/media/forum/social 采集器结果统一回填错误分类
    # v10.3 修复: 只对失败源回填——此前成功源也被 classify_crawl_error(None)
    # 标成 "unknown"，污染内存对象的错误语义
    for r in results:
        if not r.success and not getattr(r, "error_type", ""):
            r.error_type = classify_crawl_error(r.error)

    return results
