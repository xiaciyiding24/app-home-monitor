# -*- coding: utf-8 -*-
"""v10.2 模块测试：爬取健壮性 + 分析深化。

覆盖：
  爬取强化 A：UA 指纹池（池非空/合法/轮换/兼容旧常量）
  爬取强化 B：代理解析 build_proxy_options
  爬取强化 C：错误分类 classify_crawl_error + ScrapeResult.error_type 回填链
  爬取强化 D：SPA 域名外置 is_spa_url（主机后缀匹配/通配/AppConfig.spa）
  分析强化 E：crawl_health（连续失败/成功率/降级判定/建议/汇总渲染/入库记录）
  分析强化 F：competitor_comparator（公式等价/classify_trend/DB 版指标/多期趋势）
  存储层：source_status 表读写、get_intensity_counts 聚合
  Word 板块：板块 12 与 11.6 的空安全 + 内容渲染

全部离线 mock，无网络请求、无真实浏览器。
"""
import os
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.dont_write_bytecode = True

SKILL_DIR = Path(__file__).resolve().parent.parent


def _new_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


# ============================================================
# 1. 爬取强化 A：UA 指纹池
# ============================================================

class TestUAPOOL(unittest.TestCase):
    def test_pools_nonempty_and_valid(self):
        import scraper
        self.assertGreaterEqual(len(scraper.MOBILE_UA_POOL), 5)
        self.assertGreaterEqual(len(scraper.DESKTOP_UA_POOL), 3)
        for ua in scraper.MOBILE_UA_POOL:
            self.assertIn("Mobile", ua, f"移动 UA 应含 Mobile 标记: {ua}")
            self.assertTrue(ua.startswith("Mozilla/5.0"))
        for ua in scraper.DESKTOP_UA_POOL:
            self.assertNotIn("iPhone", ua)
            self.assertTrue(ua.startswith("Mozilla/5.0"))

    def test_pools_unique(self):
        import scraper
        self.assertEqual(len(scraper.MOBILE_UA_POOL), len(set(scraper.MOBILE_UA_POOL)))
        self.assertEqual(len(scraper.DESKTOP_UA_POOL), len(set(scraper.DESKTOP_UA_POOL)))

    def test_legacy_constants_kept_in_pool(self):
        """旧常量保留在池首（向后兼容：外部引用 MOBILE_UA 不断裂）"""
        import scraper
        self.assertEqual(scraper.MOBILE_UA_POOL[0], scraper.MOBILE_UA)
        self.assertEqual(scraper.DESKTOP_UA_POOL[0], scraper.DESKTOP_UA)

    def test_pick_user_agent_returns_pool_member(self):
        import scraper
        for _ in range(20):
            self.assertIn(scraper.pick_user_agent("mobile"), scraper.MOBILE_UA_POOL)
            self.assertIn(scraper.pick_user_agent("desktop"), scraper.DESKTOP_UA_POOL)

    def test_pick_user_agent_injectable_rng(self):
        """注入固定种子 rng：结果可复现（测试确定性）"""
        import scraper
        rng = random.Random(42)
        seq1 = [scraper.pick_user_agent("mobile", rng=rng) for _ in range(10)]
        rng2 = random.Random(42)
        seq2 = [scraper.pick_user_agent("mobile", rng=rng2) for _ in range(10)]
        self.assertEqual(seq1, seq2)

    def test_pick_user_agent_rotation_reaches_multiple(self):
        """随机轮换确实产生多样性（同一池 30 次采样 >= 2 种）"""
        import scraper
        samples = {scraper.pick_user_agent("mobile") for _ in range(30)}
        self.assertGreaterEqual(len(samples), 2)


# ============================================================
# 2. 爬取强化 B：代理解析
# ============================================================

class TestBuildProxyOptions(unittest.TestCase):
    def test_none_and_empty(self):
        import scraper
        self.assertIsNone(scraper.build_proxy_options(None))
        self.assertIsNone(scraper.build_proxy_options(""))
        self.assertIsNone(scraper.build_proxy_options("   "))

    def test_full_scheme(self):
        import scraper
        opt = scraper.build_proxy_options("http://127.0.0.1:7890")
        self.assertEqual(opt, {"server": "http://127.0.0.1:7890"})

    def test_socks5(self):
        import scraper
        opt = scraper.build_proxy_options("socks5://10.0.0.1:1080")
        self.assertEqual(opt, {"server": "socks5://10.0.0.1:1080"})

    def test_schemeless_defaults_http(self):
        import scraper
        opt = scraper.build_proxy_options("proxy.local:8080")
        self.assertEqual(opt, {"server": "http://proxy.local:8080"})

    def test_invalid_returns_none(self):
        import scraper
        self.assertIsNone(scraper.build_proxy_options("http://"))
        self.assertIsNone(scraper.build_proxy_options("://"))
        self.assertIsNone(scraper.build_proxy_options("not a url : : //"))

    def test_appscraper_accepts_proxy_kwarg(self):
        """AppScraper 构造函数接受 proxy 参数（默认 None）"""
        import scraper
        s1 = scraper.AppScraper()
        self.assertIsNone(s1.proxy)
        s2 = scraper.AppScraper(proxy="http://p:1")
        self.assertEqual(s2.proxy, "http://p:1")


# ============================================================
# 3. 爬取强化 C：错误分类
# ============================================================

class TestClassifyCrawlError(unittest.TestCase):
    def test_empty_is_unknown(self):
        import scraper
        self.assertEqual(scraper.classify_crawl_error(None), "unknown")
        self.assertEqual(scraper.classify_crawl_error(""), "unknown")

    def test_anticrawl(self):
        import scraper
        for msg in ["页面命中反爬关键词: 403", "检测到验证码 iframe",
                    "HTTP 429 反爬状态码", "标题疑似反爬: Forbidden",
                    "headless 特征暴露（navigator.webdriver=True）"]:
            self.assertEqual(scraper.classify_crawl_error(msg), "anticrawl", msg)

    def test_network(self):
        import scraper
        for msg in ["net::ERR_CONNECTION_REFUSED", "Navigation failed: timeout",
                    "Timeout 30000ms exceeded", "页面导航超时",
                    "SSL certificate error"]:
            self.assertEqual(scraper.classify_crawl_error(msg), "network", msg)

    def test_browser(self):
        import scraper
        for msg in ["浏览器启动失败: xxx", "Executable doesn't exist at ...",
                    "Target closed", "Browser has been closed"]:
            self.assertEqual(scraper.classify_crawl_error(msg), "browser", msg)

    def test_playwright_missing_and_no_page(self):
        import scraper
        self.assertEqual(scraper.classify_crawl_error("playwright未安装"), "playwright_missing")
        self.assertEqual(scraper.classify_crawl_error("该APP无公开Web首页，不可爬取"), "no_page")

    def test_parse_and_unknown(self):
        import scraper
        self.assertEqual(scraper.classify_crawl_error("选择器失效导致提取失败"), "parse")
        self.assertEqual(scraper.classify_crawl_error("某些没见过的奇怪错误"), "unknown")

    def test_priority_playwright_over_others(self):
        """具体类型优先于宽泛类型（playwright_missing 不落进 browser/network）"""
        import scraper
        self.assertEqual(scraper.classify_crawl_error("playwright未安装，浏览器启动失败"),
                         "playwright_missing")

    def test_error_types_complete(self):
        import scraper
        self.assertEqual(set(scraper.ERROR_TYPES),
                         {"anticrawl", "network", "browser", "playwright_missing",
                          "no_page", "parse", "unknown"})

    def test_scrape_result_has_error_type_field(self):
        import scraper
        r = scraper.ScrapeResult(app_key="k", app_name="n")
        self.assertEqual(r.error_type, "")


class TestErrorTypeBackfill(unittest.TestCase):
    """scrape_apps 的统一回填链：用 fake scraper.scrape 注入失败结果验证分类落地"""

    def test_backfill_via_scrape_apps_non_scrapable(self):
        """不可爬源（scrapable=none）不需要浏览器，直接走结果分支并可分类"""
        import scraper
        from app_registry import AppConfig
        cfg = AppConfig(key="t_none", name="测试无首页", category="测试",
                        url="", scrapable="none", needs_js=False, ua_type="mobile",
                        product_selector="", carousel_selector="", notes="")
        results = scraper.scrape_apps({"t_none": cfg}, str(SKILL_DIR / "data"))
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].error_type, "no_page")


# ============================================================
# 4. 爬取强化 D：SPA 域名匹配
# ============================================================

class TestIsSpaUrl(unittest.TestCase):
    def test_known_spa_hosts(self):
        import scraper
        for url in ["https://jr.jd.com/", "https://m.jd.com/index",
                    "https://fund.antfortune.com/portal",
                    "http://jr.jd.com"]:
            self.assertTrue(scraper.is_spa_url(url), url)

    def test_subdomain_match(self):
        import scraper
        self.assertTrue(scraper.is_spa_url("https://a.b.antfortune.com/x"))

    def test_non_spa(self):
        import scraper
        for url in ["https://www.baidu.com/", "https://example.com/jr.jd.com",
                    "https://m.jd.com.evil.com/", "", "not-a-url"]:
            self.assertFalse(scraper.is_spa_url(url), url)

    def test_substring_trick_not_matched(self):
        """主机后缀匹配不受 URL 路径里的伪域名欺骗（v10.1 子串匹配会误判）"""
        import scraper
        self.assertFalse(scraper.is_spa_url("https://good.com/?ref=jr.jd.com"))

    def test_case_insensitive(self):
        import scraper
        self.assertTrue(scraper.is_spa_url("https://JR.JD.COM/"))

    def test_extra_patterns(self):
        import scraper
        self.assertFalse(scraper.is_spa_url("https://spa.example.com/"))
        self.assertTrue(scraper.is_spa_url("https://spa.example.com/",
                                           extra_patterns=["spa.example.com"]))

    def test_patterns_module_level(self):
        import scraper
        self.assertIsInstance(scraper.SPA_DOMAIN_PATTERNS, list)
        self.assertIn("jr.jd.com", scraper.SPA_DOMAIN_PATTERNS)


# ============================================================
# 5. 分析强化 E：crawl_health
# ============================================================

class TestCrawlHealthPure(unittest.TestCase):
    def test_consecutive_failures(self):
        from crawl_health import compute_consecutive_failures
        self.assertEqual(compute_consecutive_failures([False, False, True]), 2)
        self.assertEqual(compute_consecutive_failures([True, False, False]), 0)
        self.assertEqual(compute_consecutive_failures([]), 0)
        self.assertEqual(compute_consecutive_failures([False, False, False]), 3)

    def test_success_rate(self):
        from crawl_health import compute_success_rate
        self.assertEqual(compute_success_rate([True, True, False]), 0.667)
        self.assertEqual(compute_success_rate([]), 1.0)
        self.assertEqual(compute_success_rate([False]), 0.0)

    def test_is_degraded(self):
        from crawl_health import is_degraded, DEGRADED_THRESHOLD
        self.assertFalse(is_degraded(2))
        self.assertTrue(is_degraded(3))
        self.assertEqual(DEGRADED_THRESHOLD, 3)
        self.assertTrue(is_degraded(2, threshold=2))

    def test_recommend_for_error(self):
        from crawl_health import recommend_for_error
        for etype in ("anticrawl", "network", "browser", "playwright_missing",
                      "no_page", "parse", "unknown"):
            rec = recommend_for_error(etype)
            self.assertTrue(rec, f"{etype} 建议不应为空")
        # 未知类型兜底不炸
        self.assertTrue(recommend_for_error("never-seen-type"))
        # 反爬建议应提到代理
        self.assertIn("proxy", recommend_for_error("anticrawl").lower())


class _FakeResult:
    def __init__(self, key, name, ok, error=None, error_type="", source_type="app"):
        self.app_key = key
        self.app_name = name
        self.category = "测试类"
        self.success = ok
        self.error = error
        self.error_type = error_type
        self.source_type = source_type


class TestBuildSourceHealth(unittest.TestCase):
    def test_current_run_only(self):
        from crawl_health import build_source_health
        results = [
            _FakeResult("a", "A", True),
            _FakeResult("b", "B", False, error="页面命中反爬关键词: 403"),
            _FakeResult("c", "C", False, error="net::ERR_CONNECTION_RESET"),
        ]
        h = build_source_health(results)
        self.assertEqual(h["total_sources"], 3)
        self.assertEqual(h["ok_count"], 1)
        self.assertEqual(h["fail_count"], 2)
        self.assertEqual(h["success_rate"], 0.333)
        # 无 error_type 时自动补分类
        self.assertEqual(h["error_type_distribution"].get("anticrawl"), 1)
        self.assertEqual(h["error_type_distribution"].get("network"), 1)
        self.assertEqual(h["degraded_sources"], [])  # 无历史 → 连续失败 0

    def test_empty_results(self):
        from crawl_health import build_source_health
        h = build_source_health([])
        self.assertEqual(h["total_sources"], 0)
        self.assertEqual(h["success_rate"], 1.0)

    def test_history_consecutive_failures(self):
        """历史 [ok, fail, fail] → 连续失败 2（未达降级阈值 3）、成功率 1/3"""
        from crawl_health import build_source_health

        class _FakeStorage:
            def get_recent_source_status(self, last_runs=10, source_key=None):
                return [
                    {"run_id": 1, "source_key": "a", "ok": 1},
                    {"run_id": 2, "source_key": "a", "ok": 0},
                    {"run_id": 3, "source_key": "a", "ok": 0},
                ]

        h = build_source_health([_FakeResult("a", "A", False, error="x")],
                                storage=_FakeStorage())
        self.assertEqual(h["degraded_sources"], [])
        rec = [r for r in h["records"] if r["source_key"] == "a"][0]
        self.assertEqual(rec["consecutive_failures"], 2)
        self.assertEqual(rec["recent_success_rate"], 0.333)
        self.assertEqual(rec["history_runs"], 3)

    def test_history_triggers_degraded(self):
        from crawl_health import build_source_health

        class _FakeStorage:
            def get_recent_source_status(self, last_runs=10, source_key=None):
                # 3 次全失败（升序）
                return [{"run_id": i, "source_key": "a", "ok": 0} for i in (1, 2, 3)]

        h = build_source_health([_FakeResult("a", "A", False, error="403 反爬",
                                             error_type="anticrawl")],
                                storage=_FakeStorage())
        self.assertEqual(len(h["degraded_sources"]), 1)
        d = h["degraded_sources"][0]
        self.assertEqual(d["consecutive_failures"], 3)
        self.assertIn("a", h["recommendations"])

    def test_storage_exception_swallowed(self):
        from crawl_health import build_source_health

        class _BadStorage:
            def get_recent_source_status(self, **kw):
                raise RuntimeError("no table")

        h = build_source_health([_FakeResult("a", "A", True)], storage=_BadStorage())
        self.assertEqual(h["total_sources"], 1)

    def test_render_summary(self):
        from crawl_health import build_source_health, render_health_summary
        h = build_source_health([_FakeResult("a", "A", True), _FakeResult("b", "B", True)])
        s = render_health_summary(h)
        self.assertIn("100%", s)
        self.assertIn("降级源 0", s)
        self.assertEqual(render_health_summary({}), "源健康度：无数据")

    def test_build_status_records(self):
        from crawl_health import build_status_records
        records = build_status_records([
            _FakeResult("a", "A", True),
            _FakeResult("b", "B", False, error="403", error_type="anticrawl"),
            _FakeResult("", "nokey", True),  # 无 key 跳过
        ])
        self.assertEqual(len(records), 2)
        self.assertTrue(records[0].ok)
        self.assertFalse(records[1].ok)
        self.assertEqual(records[1].error_type, "anticrawl")
        self.assertEqual(records[1].source_type, "app")


# ============================================================
# 6. 存储层：source_status + 强度计数
# ============================================================

class TestSourceStatusStorage(unittest.TestCase):
    def setUp(self):
        from storage import RunStorage
        self.db = _new_db()
        self.storage = RunStorage(self.db)

    def tearDown(self):
        self.storage.close()
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_table_created(self):
        conn = self.storage._get_conn()
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='source_status'"
        ).fetchall()
        self.assertTrue(rows)

    def test_insert_and_query(self):
        from storage import SourceStatusRecord
        rid = self.storage.insert_run("测试")
        n = self.storage.insert_source_status(rid, [
            SourceStatusRecord(source_key="a", source_name="A", ok=True),
            SourceStatusRecord(source_key="b", source_name="B", ok=False,
                               error_type="anticrawl", error_text="403"),
        ])
        self.assertEqual(n, 2)
        rows = self.storage.get_recent_source_status(last_runs=5)
        self.assertEqual(len(rows), 2)
        by_key = {r["source_key"]: r for r in rows}
        self.assertEqual(by_key["a"]["ok"], 1)
        self.assertEqual(by_key["b"]["error_type"], "anticrawl")

    def test_query_filter_by_source(self):
        from storage import SourceStatusRecord
        rid = self.storage.insert_run("测试")
        self.storage.insert_source_status(rid, [
            SourceStatusRecord(source_key="a", source_name="A", ok=True),
            SourceStatusRecord(source_key="b", source_name="B", ok=False),
        ])
        rows = self.storage.get_recent_source_status(last_runs=5, source_key="b")
        self.assertEqual([r["source_key"] for r in rows], ["b"])

    def test_insert_empty(self):
        self.assertEqual(self.storage.insert_source_status(1, []), 0)

    def test_error_text_truncated(self):
        from storage import SourceStatusRecord
        rid = self.storage.insert_run("测试")
        self.storage.insert_source_status(rid, [
            SourceStatusRecord(source_key="x", source_name="X", ok=False,
                               error_text="E" * 2000),
        ])
        rows = self.storage.get_recent_source_status()
        self.assertLessEqual(len(rows[0]["error_text"]), 500)


def _img_file(tmpdir: str, content: bytes, name: str) -> str:
    """写一个临时图片文件（insert_frame 按内容 sha256 作为 image_hash）"""
    path = os.path.join(tmpdir, name)
    with open(path, "wb") as f:
        f.write(content)
    return path


class TestIntensityCountsStorage(unittest.TestCase):
    def setUp(self):
        import shutil
        from storage import (RunStorage, FrameRecord, ProductRecord,
                             TextAdRecord, ModuleRecord)
        self.db = _new_db()
        self.storage = RunStorage(self.db)
        self.tmpdir = tempfile.mkdtemp()
        rid = self.storage.insert_run("run1")
        # app1: 3 帧（内容 A,A,B → unique=2），1 帧有 vision_slogan（verified=1）
        self.storage.insert_frame(rid, FrameRecord(
            app_key="app1", app_name="应用一", frame_index=1,
            image_path=_img_file(self.tmpdir, b"content-A", "a1.png"),
            vision_slogan="slogan A"))
        self.storage.insert_frame(rid, FrameRecord(
            app_key="app1", app_name="应用一", frame_index=2,
            image_path=_img_file(self.tmpdir, b"content-A", "a2.png"),
            vision_slogan=""))  # 重复内容 + 未校验
        self.storage.insert_frame(rid, FrameRecord(
            app_key="app1", app_name="应用一", frame_index=3,
            image_path=_img_file(self.tmpdir, b"content-B", "a3.png")))
        self.storage.insert_frame(rid, FrameRecord(
            app_key="app2", app_name="应用二", frame_index=1,
            image_path=_img_file(self.tmpdir, b"content-X", "b1.png")))
        self.storage.bulk_insert_products(rid, [
            ProductRecord(app_key="app1", app_name="应用一", name="P1"),
            ProductRecord(app_key="app1", app_name="应用一", name="P2"),
        ])
        self.storage.bulk_insert_text_ads(rid, [
            TextAdRecord(source_key="app1", source_name="应用一",
                         ad_text="新客立减", content_hash="t1", ad_intent="拉新"),
            TextAdRecord(source_key="app1", source_name="应用一",
                         ad_text="签到有礼", content_hash="t2", ad_intent="促活"),
        ])
        self.storage.bulk_insert_modules(rid, [
            ModuleRecord(app_key="app1", kind="nav", label="首页"),
        ])

    def tearDown(self):
        self.storage.close()
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_counts_aggregated(self):
        rows = {r["app_key"]: r for r in self.storage.get_intensity_counts(1)}
        a1 = rows["app1"]
        self.assertEqual(a1["frame_count"], 3)
        self.assertEqual(a1["unique_hash"], 2)     # h1,h1,h3 → 2
        self.assertEqual(a1["verified"], 1)
        self.assertEqual(a1["product_count"], 2)
        self.assertEqual(a1["text_ad_count"], 2)
        self.assertEqual(a1["intent_kinds"], 2)    # 拉新/促活
        self.assertEqual(a1["module_count"], 1)
        self.assertEqual(rows["app2"]["frame_count"], 1)

    def test_empty_run(self):
        rid2 = self.storage.insert_run("run2")
        self.assertEqual(self.storage.get_intensity_counts(rid2), [])


# ============================================================
# 7. 分析强化 F：强度公式与趋势
# ============================================================

class TestIntensityFormula(unittest.TestCase):
    def test_zero_counts(self):
        from competitor_comparator import intensity_score_from_counts
        self.assertEqual(intensity_score_from_counts(0, 0, 0, 0, 0, 0, 0), 0.0)

    def test_known_value(self):
        """手工算一遍：3帧2产品2广告1模块，唯一素材2，校验1，意图2"""
        from competitor_comparator import intensity_score_from_counts
        # quantity: 3*5+2*3+2*2+1*1=26 → 52.0
        # diversity: 2/3 → 66.7；quality: 1/3 → 33.3；intent: 2/4 → 50.0
        # total = .4*52 + .2*66.7 + .2*33.3 + .2*50 = 20.8+13.3+6.7+10 = 50.8
        score = intensity_score_from_counts(3, 2, 2, 1, 2, 1, 2)
        self.assertAlmostEqual(score, 50.8, delta=0.15)

    def test_equivalence_with_compute_metric(self):
        """DB 版公式与内存版 compute_metric 打分一致（同一份数据）"""
        from competitor_comparator import compute_metric
        from scraper import ScrapeResult, CarouselFrame, Product, TextAd

        r = ScrapeResult(app_key="eq", app_name="等价源", source_type="app")
        f1 = CarouselFrame(frame_index=1, image_url="u1")
        f1.vision_result = {"ad_slogan": "S1"}
        f2 = CarouselFrame(frame_index=2, image_url="u2")
        r.carousel_frames = [f1, f2]
        r.products = [Product(name="理财产品A"), Product(name="基金B")]
        r.text_ads = [
            TextAd(ad_text="新客礼包", ad_intent="拉新", content_hash="t1"),
            TextAd(ad_text="每日签到", ad_intent="促活", content_hash="t2"),
        ]

        class _Mod:
            label = "黄金"

        r.page_modules = [_Mod()]
        m_mem = compute_metric(r)
        m_db = __import__("competitor_comparator").compute_metric_from_counts(
            app_key="eq", app_name="等价源", category="", source_type="app",
            carousel_count=2, product_count=2, text_ad_count=2, module_count=1,
            unique_frame_keys=2, verified_frames=1, intent_kinds=2)
        self.assertEqual(m_mem.intensity_score, m_db.intensity_score)


class TestClassifyTrend(unittest.TestCase):
    def test_insufficient(self):
        from competitor_comparator import classify_trend
        self.assertEqual(classify_trend([]), "insufficient")
        self.assertEqual(classify_trend([50.0]), "insufficient")

    def test_up_down_flat(self):
        from competitor_comparator import classify_trend
        self.assertEqual(classify_trend([10.0, 20.0]), "up")
        self.assertEqual(classify_trend([20.0, 10.0]), "down")
        self.assertEqual(classify_trend([50.0, 51.0]), "flat")
        self.assertEqual(classify_trend([50.0, 60.0]), "up")     # +20%
        self.assertEqual(classify_trend([100.0, 90.0]), "down")  # -10%

    def test_zero_to_positive_is_up(self):
        from competitor_comparator import classify_trend
        self.assertEqual(classify_trend([0.0, 5.0]), "up")
        self.assertEqual(classify_trend([0.0, 0.0]), "flat")


class TestIntensityTrend(unittest.TestCase):
    def setUp(self):
        from storage import (RunStorage, FrameRecord, ProductRecord,
                             save_results_to_storage)
        self.db = _new_db()
        self.storage = RunStorage(self.db)
        self.tmpdir = tempfile.mkdtemp()

        # run1：app1 强度低（1 帧）
        rid1 = self.storage.insert_run("run1", ts="2026-08-14 10:00:00")
        self.storage.insert_frame(rid1, FrameRecord(
            app_key="app1", app_name="应用一", frame_index=1,
            image_path=_img_file(self.tmpdir, b"run1-a", "r1a.png")))
        save_results_to_storage(self.storage, rid1, [])

        # run2：app1 强度翻倍（4 帧全唯一）+ app2 出现
        rid2 = self.storage.insert_run("run2", ts="2026-08-15 10:00:00")
        for i in range(1, 5):
            self.storage.insert_frame(rid2, FrameRecord(
                app_key="app1", app_name="应用一", frame_index=i,
                image_path=_img_file(self.tmpdir, f"run2-a{i}".encode(), f"r2a{i}.png")))
        self.storage.insert_frame(rid2, FrameRecord(
            app_key="app2", app_name="应用二", frame_index=1,
            image_path=_img_file(self.tmpdir, b"run2-c", "r2c.png")))
        self.storage.bulk_insert_products(rid2, [
            ProductRecord(app_key="app1", app_name="应用一", name="P"),
        ])
        save_results_to_storage(self.storage, rid2, [])

    def tearDown(self):
        self.storage.close()
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_trend_structure(self):
        from competitor_comparator import intensity_trend
        t = intensity_trend(self.storage, max_runs=8)
        self.assertEqual(len(t["runs"]), 2)
        # 时间升序
        self.assertLess(t["runs"][0]["ts"], t["runs"][1]["ts"])
        self.assertIn("app1", t["series"])
        self.assertIn("app2", t["series"])
        s1 = t["series"]["app1"]
        self.assertEqual(len(s1["scores"]), 2)
        self.assertEqual(s1["trend"], "up")
        self.assertEqual(s1["trend_cn"], "上升")
        self.assertGreater(s1["delta"], 0)
        self.assertIn("app1", t["risers"])

    def test_app_filter(self):
        from competitor_comparator import intensity_trend
        t = intensity_trend(self.storage, app_keys=["app2"], max_runs=8)
        self.assertEqual(list(t["series"].keys()), ["app2"])

    def test_empty_storage(self):
        from storage import RunStorage
        from competitor_comparator import intensity_trend
        db2 = _new_db()
        st = RunStorage(db2)
        try:
            t = intensity_trend(st, max_runs=8)
            self.assertEqual(t["series"], {})
            self.assertEqual(t["runs"], [])
        finally:
            st.close()
            os.unlink(db2)


# ============================================================
# 8. Word 板块：板块 12 与 11.6
# ============================================================

class TestWordSections(unittest.TestCase):
    def _doc(self):
        from docx import Document
        return Document()

    def test_health_section_empty_skipped(self):
        """health_report=None / 空数据 → 不添加任何标题"""
        from word_exporter import _add_crawl_health_section
        doc = self._doc()
        _add_crawl_health_section(doc, None, font_name="SimSun")
        _add_crawl_health_section(doc, {"total_sources": 0}, font_name="SimSun")
        texts = [p.text for p in doc.paragraphs]
        self.assertFalse(any("源健康度" in t for t in texts))

    def test_health_section_rendered(self):
        from word_exporter import _add_crawl_health_section
        from crawl_health import build_source_health
        results = [
            _FakeResult("a", "A", True),
            _FakeResult("b", "B", False, error="403 反爬", error_type="anticrawl"),
        ]
        h = build_source_health(results)
        doc = self._doc()
        _add_crawl_health_section(doc, h, font_name="SimSun")
        texts = [p.text for p in doc.paragraphs]
        self.assertTrue(any("十二、源健康度" in t for t in texts))
        self.assertTrue(any("失败原因分布" in t for t in texts))
        # 表格：错误分布表已渲染
        self.assertGreaterEqual(len(doc.tables), 1)

    def test_intensity_trend_section_skipped(self):
        from word_exporter import _add_intensity_trend_section
        doc = self._doc()
        _add_intensity_trend_section(doc, None, font_name="SimSun")
        _add_intensity_trend_section(doc, {"runs": [], "series": {}}, font_name="SimSun")
        # 单 run 也不渲染
        _add_intensity_trend_section(doc, {"runs": [{"run_id": 1, "ts": "t"}],
                                           "series": {"a": {"app_name": "A",
                                                            "scores": [10.0],
                                                            "delta": 0, "trend": "insufficient",
                                                            "trend_cn": "数据不足"}}},
                                     font_name="SimSun")
        texts = [p.text for p in doc.paragraphs]
        self.assertFalse(any("11.6" in t for t in texts))

    def test_intensity_trend_section_rendered(self):
        from word_exporter import _add_intensity_trend_section
        doc = self._doc()
        _add_intensity_trend_section(doc, {
            "runs": [{"run_id": 1, "ts": "2026-08-14 10:00:00"},
                     {"run_id": 2, "ts": "2026-08-15 10:00:00"}],
            "series": {"app1": {"app_name": "应用一", "scores": [10.0, 40.0],
                                "delta": 30.0, "trend": "up", "trend_cn": "上升"},
                       "app2": {"app_name": "应用二", "scores": [30.0, 12.0],
                                "delta": -18.0, "trend": "down", "trend_cn": "下降"}},
            "risers": ["app1"], "fallers": ["app2"],
        }, font_name="SimSun")
        texts = [p.text for p in doc.paragraphs]
        self.assertTrue(any("11.6 广告强度多期趋势" in t for t in texts))
        self.assertTrue(any("投放强度上升" in t for t in texts))
        self.assertTrue(any("投放强度回落" in t for t in texts))

    def test_create_word_report_accepts_new_params(self):
        """create_word_report 新参数签名兼容（不真正出报告，仅签名检查）"""
        import inspect
        from word_exporter import create_word_report
        sig = inspect.signature(create_word_report)
        self.assertIn("health_report", sig.parameters)
        self.assertIn("intensity_trend_report", sig.parameters)
        self.assertEqual(sig.parameters["health_report"].default, None)
        self.assertEqual(sig.parameters["intensity_trend_report"].default, None)


# ============================================================
# 9. collector / run 接线
# ============================================================

class TestCollectorWiring(unittest.TestCase):
    def test_collect_sources_signature(self):
        import inspect
        from collector import collect_sources
        sig = inspect.signature(collect_sources)
        self.assertIn("proxy", sig.parameters)
        self.assertIsNone(sig.parameters["proxy"].default)

    def test_scrape_apps_signature(self):
        import inspect
        from scraper import scrape_apps
        sig = inspect.signature(scrape_apps)
        self.assertIn("proxy", sig.parameters)
        self.assertIsNone(sig.parameters["proxy"].default)

    def test_run_cli_has_proxy_arg(self):
        """argparse 定义了 --proxy 且默认读 MONITOR_PROXY 环境变量"""
        import run as run_mod
        src = Path(run_mod.__file__).read_text(encoding="utf-8")
        self.assertIn('"--proxy"', src)
        self.assertIn("MONITOR_PROXY", src)


if __name__ == "__main__":
    unittest.main()
