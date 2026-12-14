# -*- coding: utf-8 -*-
"""
scraper_cache.py - v10.7 爬取性能优化工具

本模块包含：
- ResponseCache：基于 URL+UA 哈希的内存响应缓存，避免同源短时间重复请求
- RateLimiter：基于域名的滑动窗口限流器（防止被目标站点限速）
- parallel_apps：将同一 source_type 内的多个 app 并行处理（共享 browser，context 隔离）

设计原则：
- 全模块 fail-open（任何异常不影响主采集）
- 单元测试可注入 rng 模拟时间（无 sleep 实际等待）
- 默认参数保守（缓存 TTL=300s、限流窗口=10s=10 req）

注：缓存仅在单次 run 内有效（in-memory），跨 run 不持久化（避免污染）。
"""

from __future__ import annotations

import threading
import hashlib
import time
from collections import defaultdict, deque
from typing import Optional, Dict, Any, Tuple, List, Callable


# ============================================================
# 响应缓存（避免短时间内重复请求同 URL）
# ============================================================
class ResponseCache:
    """基于 URL 哈希的内存响应缓存。

    - 默认 TTL=300s（5 分钟），过期自动失效
    - key 由 URL + UA + Accept-Language 拼接 hash
    - 线程安全（Lock 保护内部 dict）
    - max_size 限制（LRU 淘汰最旧条目）

    使用场景：
    - 同一 run 内多 app 共享同一 CDN 资源
    - 同一 app 多 page 共享同一基础资源
    - 抓取失败重试时回退到上次成功响应
    """

    def __init__(self, ttl_sec: int = 300, max_size: int = 500):
        self.ttl_sec = ttl_sec
        self.max_size = max_size
        self._cache: Dict[str, Tuple[float, Any]] = {}
        self._lock = threading.Lock()
        self.hit = 0
        self.miss = 0

    @staticmethod
    def _make_key(url: str, ua: str = "", lang: str = "zh-CN") -> str:
        raw = f"{url}|{ua}|{lang}".encode()
        return hashlib.md5(raw).hexdigest()

    def get(self, url: str, ua: str = "", lang: str = "zh-CN") -> Optional[Any]:
        key = self._make_key(url, ua, lang)
        now = time.time()
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                self.miss += 1
                return None
            ts, value = entry
            if now - ts > self.ttl_sec:
                self._cache.pop(key, None)
                self.miss += 1
                return None
            self.hit += 1
            return value

    def set(self, url: str, value: Any, ua: str = "", lang: str = "zh-CN") -> None:
        key = self._make_key(url, ua, lang)
        with self._lock:
            # 容量控制：满了清掉最旧的 20%
            if len(self._cache) >= self.max_size:
                sorted_keys = sorted(self._cache.items(), key=lambda kv: kv[1][0])
                evict_n = max(1, self.max_size // 5)
                for old_key, _ in sorted_keys[:evict_n]:
                    self._cache.pop(old_key, None)
            self._cache[key] = (time.time(), value)

    def clear(self) -> None:
        with self._lock:
            self._cache.clear()
            self.hit = 0
            self.miss = 0

    def stats(self) -> Dict[str, int]:
        with self._lock:
            return {"size": len(self._cache), "hit": self.hit,
                    "miss": self.miss, "max_size": self.max_size}


# ============================================================
# 域名限流器（滑动窗口）
# ============================================================
class DomainRateLimiter:
    """基于主机名的滑动窗口限流器。

    - 默认每域名每窗口 max_req=10 个请求，窗口 window_sec=10s
    - 多线程安全（Lock 保护）
    - 超限时返回 wait_sec（调用方可 sleep 或放弃）

    使用场景：
    - 同站点被识别为同 app 时避免短时间高并发
    - 多 app 共享同一 CDN 域名（银行/券商的静态资源）
    """

    def __init__(self, max_req: int = 10, window_sec: float = 10.0):
        self.max_req = max_req
        self.window_sec = window_sec
        self._records: Dict[str, deque] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _host(url: str) -> str:
        try:
            from urllib.parse import urlparse
            return (urlparse(url).hostname or "").lower()
        except Exception:
            return ""

    def acquire(self, url: str) -> float:
        """尝试获取令牌。返回需等待秒数（0 = 立即放行）。"""
        host = self._host(url)
        if not host:
            return 0.0
        with self._lock:
            now = time.time()
            dq = self._records.setdefault(host, deque())
            # 滑动窗口：清掉过期的
            while dq and (now - dq[0]) > self.window_sec:
                dq.popleft()
            if len(dq) >= self.max_req:
                wait = self.window_sec - (now - dq[0])
                return max(0.0, wait)
            dq.append(now)
            return 0.0

    def reset(self, host: Optional[str] = None) -> None:
        with self._lock:
            if host:
                self._records.pop(host, None)
            else:
                self._records.clear()


# ============================================================
# 单 run 全局缓存 / 限流器实例
# ============================================================
# 单例：默认 5 分钟 TTL、最大 5000 条（每个 run 的 CDN 资源够用）
RUN_CACHE = ResponseCache(ttl_sec=300, max_size=5000)
RUN_RATE_LIMITER = DomainRateLimiter(max_req=15, window_sec=10.0)


def reset_run_state() -> None:
    """在 run 入口处调用，重置单次 run 的累积状态。"""
    RUN_CACHE.clear()
    RUN_RATE_LIMITER.reset()


# ============================================================
# 并行多 app 采集（同一类源内并发）
# ============================================================
def parallel_apps_scrape(
    app_configs: List,
    scrape_func: Callable,
    max_workers: int = 2,
    **scrape_kwargs,
) -> List:
    """并发抓取多个 app（共享 scrape_apps 流程但启用多 context 并行）。

    Args:
        app_configs: AppConfig 列表
        scrape_func: 单 app 抓取函数（签名为 func(app_config) -> ScrapeResult）
        max_workers: 并发数（默认 2，金融站点反爬强不建议 >3）
        **scrape_kwargs: 透传给 scrape_func 的额外参数

    Returns:
        ScrapeResult 列表（按 app_configs 顺序，与串行一致便于入库排序）

    注意事项：
    - 共享 browser 的并发可能触发站点关联检测，建议 max_workers ≤ 2
    - 单源失败不影响其他源（ThreadPoolExecutor 隔离）
    - 默认按输入顺序回收结果（避免入库时 frame_index 错位）
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    results: List = [None] * len(app_configs)  # 按索引预占位

    def _safe_scrape(cfg, **kw):
        """单 app 安全抓取（异常时返回失败 ScrapeResult）。"""
        try:
            return scrape_func(cfg, **kw)
        except Exception as e:
            from scraper import ScrapeResult
            return ScrapeResult(
                app_key=cfg.key, app_name=cfg.name, category=cfg.category,
                url=cfg.url, scrapable=cfg.scrapable, success=False,
                error=f"并行采集异常: {e}", timestamp="",
            )

    if len(app_configs) <= 1:
        # 1 个 app 不值得开线程，但仍走安全抓取（与并发路径一致行为）
        return [_safe_scrape(cfg, **scrape_kwargs) for cfg in app_configs]

    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        future_to_idx = {
            ex.submit(_safe_scrape, cfg, **scrape_kwargs): i
            for i, cfg in enumerate(app_configs)
        }
        for fut in as_completed(future_to_idx):
            idx = future_to_idx[fut]
            try:
                results[idx] = fut.result()
            except Exception as e:
                # 兜底：_safe_scrape 已处理，理论上不会到这里；保留以防极端 case
                from scraper import ScrapeResult
                cfg = app_configs[idx]
                results[idx] = ScrapeResult(
                    app_key=cfg.key, app_name=cfg.name, category=cfg.category,
                    url=cfg.url, scrapable=cfg.scrapable, success=False,
                    error=f"并行采集异常: {e}", timestamp="",
                )
    return [r for r in results if r is not None]