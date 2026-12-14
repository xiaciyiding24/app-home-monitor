#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_scraper_cache.py - v10.7 性能优化模块测试

覆盖：
- ResponseCache 命中/失效/LRU 淘汰/线程安全
- DomainRateLimiter 滑动窗口/超限等待/线程安全
- parallel_apps_scrape 顺序回收/失败兜底
- reset_run_state 单例重置
"""

from __future__ import annotations

import sys
from pathlib import Path

# 加入 scripts 路径（与 run.py 一致）
SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import threading
import time

import pytest


# ============================================================
# ResponseCache
# ============================================================
class TestResponseCache:

    def test_set_and_get(self):
        from scraper_cache import ResponseCache
        c = ResponseCache(ttl_sec=60)
        c.set("https://a.com/", "body_A")
        assert c.get("https://a.com/") == "body_A"

    def test_get_miss_returns_none(self):
        from scraper_cache import ResponseCache
        c = ResponseCache()
        assert c.get("https://nothing/") is None
        assert c.stats()["miss"] >= 1

    def test_hit_increments(self):
        from scraper_cache import ResponseCache
        c = ResponseCache()
        c.set("u1", "v1")
        for _ in range(3):
            assert c.get("u1") == "v1"
        s = c.stats()
        assert s["hit"] == 3

    def test_ua_differentiates_cache_key(self):
        from scraper_cache import ResponseCache
        c = ResponseCache()
        c.set("u1", "mobile_value", ua="mobile")
        c.set("u1", "desktop_value", ua="desktop")
        assert c.get("u1", ua="mobile") == "mobile_value"
        assert c.get("u1", ua="desktop") == "desktop_value"

    def test_ttl_expiry(self):
        from scraper_cache import ResponseCache
        c = ResponseCache(ttl_sec=0)  # 立即过期
        c.set("u", "v")
        time.sleep(0.05)
        assert c.get("u") is None  # 已过期

    def test_lru_eviction(self):
        from scraper_cache import ResponseCache
        c = ResponseCache(ttl_sec=60, max_size=10)
        for i in range(15):
            c.set(f"u{i}", f"v{i}")
        s = c.stats()
        assert s["size"] <= 10  # 触发淘汰

    def test_clear_resets_state(self):
        from scraper_cache import ResponseCache
        c = ResponseCache()
        c.set("u", "v")
        c.get("u")
        c.clear()
        s = c.stats()
        assert s["hit"] == 0
        assert s["miss"] == 0
        assert s["size"] == 0

    def test_thread_safety(self):
        from scraper_cache import ResponseCache
        c = ResponseCache()
        def worker(i):
            for _ in range(100):
                c.set(f"u{i}", f"v{i}")
                c.get(f"u{i}")
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads: t.start()
        for t in threads: t.join()
        # 不崩 = OK
        s = c.stats()
        assert s["size"] >= 1


# ============================================================
# DomainRateLimiter
# ============================================================
class TestDomainRateLimiter:

    def test_first_request_zero_wait(self):
        from scraper_cache import DomainRateLimiter
        rl = DomainRateLimiter(max_req=5, window_sec=10)
        assert rl.acquire("https://a.com/page") == 0.0

    def test_max_req_exceeded_waits(self):
        from scraper_cache import DomainRateLimiter
        rl = DomainRateLimiter(max_req=2, window_sec=1.0)
        rl.acquire("https://a.com/x")
        rl.acquire("https://a.com/y")
        wait = rl.acquire("https://a.com/z")
        assert wait > 0  # 已超限，需等待

    def test_different_hosts_independent(self):
        from scraper_cache import DomainRateLimiter
        rl = DomainRateLimiter(max_req=1, window_sec=10)
        assert rl.acquire("https://a.com/") == 0.0
        # 不同 host 独立计数
        assert rl.acquire("https://b.com/") == 0.0

    def test_invalid_url_returns_zero(self):
        from scraper_cache import DomainRateLimiter
        rl = DomainRateLimiter()
        assert rl.acquire("not a url") == 0.0
        assert rl.acquire("") == 0.0

    def test_reset_clears(self):
        from scraper_cache import DomainRateLimiter
        rl = DomainRateLimiter(max_req=1, window_sec=10)
        rl.acquire("https://a.com/")
        rl.reset()
        assert rl.acquire("https://a.com/") == 0.0

    def test_window_slides(self):
        from scraper_cache import DomainRateLimiter
        rl = DomainRateLimiter(max_req=1, window_sec=0.2)
        assert rl.acquire("https://a.com/") == 0.0
        assert rl.acquire("https://a.com/") > 0
        time.sleep(0.25)
        # 窗口已滑动，应放行
        assert rl.acquire("https://a.com/") == 0.0


# ============================================================
# parallel_apps_scrape
# ============================================================
class TestParallelAppsScrape:

    def test_single_app_skips_threading(self):
        from scraper_cache import parallel_apps_scrape
        from scraper import ScrapeResult

        def fake_scrape(cfg, **kw):
            return ScrapeResult(app_key=cfg.key, app_name=cfg.name, success=True)
        cfgs = [type("Cfg", (), {"key": "k1", "name": "n1"})()]
        results = parallel_apps_scrape(cfgs, fake_scrape, max_workers=3)
        assert len(results) == 1
        assert results[0].app_key == "k1"

    def test_results_preserve_order(self):
        from scraper_cache import parallel_apps_scrape
        from scraper import ScrapeResult

        def fake_scrape(cfg, **kw):
            # 让 index=1 先完成，但结果按原序回收
            time.sleep(0.01 * (3 - int(cfg.key[1:])))
            return ScrapeResult(app_key=cfg.key, app_name=cfg.name, success=True)
        cfgs = [type("Cfg", (), {"key": f"k{i}", "name": f"n{i}"})() for i in range(3)]
        results = parallel_apps_scrape(cfgs, fake_scrape, max_workers=3)
        assert [r.app_key for r in results] == ["k0", "k1", "k2"]

    def test_exception_fallback_to_failed_result(self):
        from scraper_cache import parallel_apps_scrape

        def bad_scrape(cfg, **kw):
            raise RuntimeError("boom")
        cfgs = [type("Cfg", (), {"key": "k1", "name": "n1",
                                  "url": "u", "scrapable": "full",
                                  "category": "c"})()]
        results = parallel_apps_scrape(cfgs, bad_scrape)
        assert len(results) == 1
        assert results[0].success is False
        assert "并行采集异常" in results[0].error


# ============================================================
# 全局单例
# ============================================================
class TestRunSingleton:

    def test_reset_run_state(self):
        from scraper_cache import RUN_CACHE, RUN_RATE_LIMITER, reset_run_state
        RUN_CACHE.set("u", "v")
        RUN_CACHE.get("u")
        RUN_RATE_LIMITER.acquire("https://a.com/")
        reset_run_state()
        assert RUN_CACHE.stats()["size"] == 0
        assert RUN_CACHE.stats()["hit"] == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])