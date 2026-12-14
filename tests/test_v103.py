# -*- coding: utf-8 -*-
"""
test_v103.py - v10.3 专项回归测试

锁定本轮 24 项修复/升级中最可自动化验证的部分：
1. sniff_image_format 统一魔数嗅检（JPEG 全变体/GIF/WEBP/BMP/AVIF）
2. _retry_download_frame JPEG 不再被拒收（魔数切片 bug 回归）
3. vision 校验结果按帧配对回填（OCR 完成序 ≠ 帧序不错位）
4. --with-video 实装（_ocr_video_posters 填充 ocr_combined）
5. Scheduler run_options 透传（--schedule 不再丢参数）
6. diff_runs 用 get_run 校验 run_id（不再 list_runs(1000) 截断）
7. post_hot_changed 基线热度 0 也可触发
8. add_video_section duration_sec=None 不崩
9. 否定词"非常"不再误判（_negated_prefix）
10. 微保/eximbank 注册表数据修正
11. _prepare_image P 模式大图不异常
"""

import sys
import os
import io
import time
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))


def _new_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


# ============================================================
# 1. 图片魔数嗅检（统一真源）
# ============================================================
class TestSniffImageFormat(unittest.TestCase):
    def test_png(self):
        from scraper import sniff_image_format
        body = b'\x89PNG\r\n\x1a\n' + b'\x00' * 20
        self.assertEqual(sniff_image_format(body), "png")

    def test_jpeg_jfif(self):
        from scraper import sniff_image_format
        body = b'\xff\xd8\xff\xe0' + b'\x00' * 20
        self.assertEqual(sniff_image_format(body), "jpg")

    def test_jpeg_exif(self):
        from scraper import sniff_image_format
        body = b'\xff\xd8\xff\xe1' + b'\x00' * 20
        self.assertEqual(sniff_image_format(body), "jpg")

    def test_jpeg_dqt_variant(self):
        """v10.3 关键回归：DQT 变体 JPEG 此前不被旧常量表覆盖"""
        from scraper import sniff_image_format
        body = b'\xff\xd8\xff\xdb' + b'\x00' * 20
        self.assertEqual(sniff_image_format(body), "jpg")

    def test_gif(self):
        from scraper import sniff_image_format
        body = b'GIF89a' + b'\x00' * 20
        self.assertEqual(sniff_image_format(body), "gif")

    def test_webp(self):
        from scraper import sniff_image_format
        body = b'RIFF' + b'\x00' * 4 + b'WEBP' + b'\x00' * 16
        self.assertEqual(sniff_image_format(body), "webp")

    def test_bmp(self):
        from scraper import sniff_image_format
        body = b'BM' + b'\x00' * 30
        self.assertEqual(sniff_image_format(body), "bmp")

    def test_not_image(self):
        from scraper import sniff_image_format
        self.assertEqual(sniff_image_format(b'<html><body>' + b'x' * 30), "")
        self.assertEqual(sniff_image_format(b""), "")
        self.assertEqual(sniff_image_format(b'\x89PN'), "")


# ============================================================
# 2. 失败帧重试下载：JPEG 不再被拒收
# ============================================================
class TestRetryDownloadJpeg(unittest.TestCase):
    def test_jpeg_accepted(self):
        """v10.3 回归：旧魔数切片 bug 下 JPEG body[:8] 对比 4 字节常量永不相等"""
        from run import _retry_download_frame
        jpeg_body = b'\xff\xd8\xff\xe0' + b'\x7f' * 300
        with tempfile.TemporaryDirectory() as td:
            with mock.patch("urllib.request.urlopen") as up:
                up.return_value.__enter__.return_value.read.return_value = jpeg_body
                frame = SimpleNamespace(image_url="https://x/y.jpg", image_path="",
                                        frame_index=1, page_url="")
                ok = _retry_download_frame(frame, td)
            self.assertTrue(ok)
            self.assertTrue(frame.image_path.endswith(".jpg"))
            self.assertTrue(os.path.exists(frame.image_path))

    def test_gif_accepted(self):
        from run import _retry_download_frame
        gif_body = b'GIF89a' + b'\x7f' * 300
        with tempfile.TemporaryDirectory() as td:
            with mock.patch("urllib.request.urlopen") as up:
                up.return_value.__enter__.return_value.read.return_value = gif_body
                frame = SimpleNamespace(image_url="https://x/y.gif", image_path="",
                                        frame_index=2, page_url="")
                ok = _retry_download_frame(frame, td)
            self.assertTrue(ok)
            self.assertTrue(frame.image_path.endswith(".gif"))

    def test_html_rejected(self):
        from run import _retry_download_frame
        html_body = b'<html><body>err</body></html>' + b'x' * 200
        with tempfile.TemporaryDirectory() as td:
            with mock.patch("urllib.request.urlopen") as up:
                up.return_value.__enter__.return_value.read.return_value = html_body
                frame = SimpleNamespace(image_url="https://x/y.jpg", image_path="",
                                        frame_index=3, page_url="")
                ok = _retry_download_frame(frame, td)
            self.assertFalse(ok)
            self.assertEqual(frame.image_path, "")


# ============================================================
# 3. vision 校验按帧配对回填
# ============================================================
class TestVisionPairing(unittest.TestCase):
    def test_vision_result_paired_to_own_frame(self):
        """OCR 完成顺序 ≠ 帧枚举顺序时，vision 结果必须回填到各自的帧。

        构造：帧 1 OCR 慢（0.3s）、帧 2 OCR 快 → 完成序 [2, 1]。
        verify_batch 按 pending 顺序（=完成序）返回带帧标识的结果，
        回填后每帧的 vision_result 必须是自己的。
        """
        import run as run_mod
        from scraper import ScrapeResult, CarouselFrame

        with tempfile.TemporaryDirectory() as td:
            p1 = os.path.join(td, "f1.png")
            p2 = os.path.join(td, "f2.png")
            for p, marker in ((p1, b"1"), (p2, b"2")):
                with open(p, "wb") as f:
                    f.write(b'\x89PNG\r\n\x1a\n' + marker * 50)

            r = ScrapeResult(app_key="t", app_name="测试", category="基金销售",
                             url="https://t/", scrapable="full")
            f1 = CarouselFrame(frame_index=1, image_path=p1)
            f2 = CarouselFrame(frame_index=2, image_path=p2)
            r.carousel_frames = [f1, f2]
            r.success = True
            r.products, r.text_ads, r.news, r.posts, r.videos = [], [], [], [], []
            results = [r]

            def fake_ocr(path, *a, **kw):
                if path.endswith("f1.png"):
                    time.sleep(0.3)   # 帧 1 慢 → 后完成
                    return {"text": "FRAME1", "confidence": 50.0,
                            "needs_vision_verify": True, "error": None}
                return {"text": "FRAME2", "confidence": 50.0,
                        "needs_vision_verify": True, "error": None}

            def fake_verify_batch(items, *a, **kw):
                # 按 items 顺序（= OCR 完成序）返回，result 里回显其 ocr_text
                return [{"ad_slogan": it.get("ocr_text", ""), "verified": True}
                        for it in items]

            with mock.patch("collector.collect_sources", return_value=results), \
                 mock.patch("ocr_extractor.extract_text_from_image", side_effect=fake_ocr), \
                 mock.patch("vision_verify.is_vision_available", return_value=True), \
                 mock.patch("vision_verify.verify_batch", side_effect=fake_verify_batch), \
                 mock.patch("commentary_engine.generate_full_commentary",
                            return_value={}), \
                 mock.patch("crawl_health.build_source_health", return_value={}), \
                 mock.patch("word_exporter.create_word_report",
                            return_value="fake.docx"), \
                 mock.patch("app_registry.resolve_sources",
                            return_value={"t": SimpleNamespace(key="t", name="测试",
                                                              source_type="app")}):
                run_mod.run_scrape_and_export(
                    "t", headless=True, output_name=os.path.join(td, "out"),
                    with_vision=True)

            # 断言：无论完成顺序如何，每帧拿到自己的 vision 结果
            self.assertEqual(f1.vision_result["ad_slogan"], "FRAME1")
            self.assertEqual(f2.vision_result["ad_slogan"], "FRAME2")


# ============================================================
# 4. --with-video 实装
# ============================================================
class TestWithVideo(unittest.TestCase):
    def test_ocr_video_posters_fills_ocr_combined(self):
        from run import _ocr_video_posters
        from scraper import ScrapeResult, VideoItem

        with tempfile.TemporaryDirectory() as td:
            poster = os.path.join(td, "v1.png")
            with open(poster, "wb") as f:
                f.write(b'\x89PNG\r\n\x1a\n' + b'\x7f' * 50)
            v = VideoItem(title="T", video_url="https://x/v.mp4", poster_path=poster)
            r = SimpleNamespace(videos=[v])
            with mock.patch("ocr_extractor.extract_text_from_image",
                            return_value={"text": "视频广告语 ABC", "confidence": 90.0}):
                _ocr_video_posters([r], with_video=True)
            self.assertEqual(v.ocr_combined, "视频广告语 ABC")

    def test_disabled_noop(self):
        from run import _ocr_video_posters
        from scraper import VideoItem
        v = VideoItem(title="T", video_url="", poster_path="")
        r = SimpleNamespace(videos=[v])
        with mock.patch("ocr_extractor.extract_text_from_image") as m:
            _ocr_video_posters([r], with_video=False)
        m.assert_not_called()
        self.assertEqual(v.ocr_combined, "")


# ============================================================
# 5. Scheduler run_options 透传
# ============================================================
class TestSchedulerRunOptions(unittest.TestCase):
    def test_run_once_passes_options(self):
        from scheduler import Scheduler
        s = Scheduler("0 9 * * *", "天天基金", headless=True,
                      run_options={"proxy": "http://127.0.0.1:7890",
                                   "with_vision": True})
        captured = {}

        def fake_export(spec, headless=True, output_name=None, **kw):
            captured.update(kw)
            captured["headless"] = headless
            return "x.docx"

        # v10.3 修复: _run_once 内部 self._log() 会真实写盘产生 data/scheduler_logs/schedule.log，
        # 测试将其重定向到临时目录，保证交付目录零 .log 残留
        with tempfile.TemporaryDirectory() as td:
            with mock.patch("scheduler.SCHEDULER_LOG_DIR",
                            __import__("pathlib").Path(td)), \
                 mock.patch("run.run_scrape_and_export", side_effect=fake_export):
                ok = s._run_once()
        self.assertTrue(ok)
        self.assertEqual(captured.get("proxy"), "http://127.0.0.1:7890")
        self.assertTrue(captured.get("with_vision"))
        self.assertTrue(captured["headless"])

    def test_run_scheduled_signature_accepts_run_options(self):
        import inspect
        from scheduler import run_scheduled
        sig = inspect.signature(run_scheduled)
        self.assertIn("run_options", sig.parameters)

    def test_interactive_mode_passes_proxy(self):
        """交互模式必须透传 MONITOR_PROXY（v10.3-24 回归）"""
        import run as run_mod
        from app_registry import BEGINNER_PRESET
        with mock.patch("builtins.input", side_effect=["a", "", ""]), \
             mock.patch.dict(os.environ, {"MONITOR_PROXY": "http://127.0.0.1:7890"},
                             clear=False), \
             mock.patch("run.run_scrape_and_export",
                        return_value="x.docx") as export_mock:
            run_mod.interactive_mode()
        kwargs = export_mock.call_args.kwargs
        self.assertEqual(kwargs.get("proxy"), "http://127.0.0.1:7890")
        self.assertTrue(kwargs.get("headless"))
        # apps_spec 是位置参数
        self.assertEqual(export_mock.call_args.args[0], ",".join(BEGINNER_PRESET))


# ============================================================
# 6-7. diff 引擎修复
# ============================================================
class TestDiffEngineFixes(unittest.TestCase):
    def setUp(self):
        self.db = _new_db()
        from storage import RunStorage
        self.storage = RunStorage(self.db)

    def tearDown(self):
        self.storage.close()
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_diff_runs_unknown_id_raises_even_beyond_list(self):
        """get_run 精确校验：run_id 存在即合法（不受 list_runs 上限影响）"""
        from diff_engine import diff_runs
        base = self.storage.insert_run("base")
        new = self.storage.insert_run("new")
        # 两个 id 都存在 → 不应 raise
        diff_runs(self.storage, base, new)
        # 不存在 → raise
        with self.assertRaises(ValueError):
            diff_runs(self.storage, base, 99999)

    def test_post_hot_changed_from_zero_baseline(self):
        """v10.3 回归：基线热度 0 的新帖，热度飙升应触发 post_hot_changed"""
        from storage import PostRecord
        from diff_engine import diff_runs
        base = self.storage.insert_run("base")
        new = self.storage.insert_run("new")
        self.storage.bulk_insert_posts(base, [
            PostRecord(source_key="guba", source_name="股吧",
                       title="帖X", reply_count=0, view_count=0, content_hash="px"),
        ])
        self.storage.bulk_insert_posts(new, [
            PostRecord(source_key="guba", source_name="股吧",
                       title="帖X", reply_count=200, view_count=2000, content_hash="px"),
        ])
        diffs = diff_runs(self.storage, base, new)
        types = {d.change_type for d in diffs}
        self.assertIn("post_hot_changed", types)


# ============================================================
# 8. Word 视频板块 duration_sec=None 不崩
# ============================================================
class TestWordVideoDurationNone(unittest.TestCase):
    def test_add_video_section_none_duration(self):
        try:
            from docx import Document
        except ImportError:
            self.skipTest("python-docx 未安装")
        from word_exporter import add_video_section
        v = SimpleNamespace(title="T", duration_sec=None, poster_path="",
                            ocr_combined="", video_url="u", transcript="")
        r = SimpleNamespace(app_name="A", app_key="a", videos=[v])
        doc = Document()
        add_video_section(doc, [r], "SimSun")  # 不应抛 TypeError
        self.assertTrue(True)


# ============================================================
# 9. 否定词修复
# ============================================================
class TestNegationFix(unittest.TestCase):
    def test_negation_words_no_dup(self):
        from text_analysis import NEGATION_WORDS
        self.assertEqual(len(NEGATION_WORDS), len(set(NEGATION_WORDS)))

    def test_very_is_not_negation(self):
        from text_analysis import _negated_prefix
        self.assertFalse(_negated_prefix("非常"))
        self.assertFalse(_negated_prefix("看非常"))

    def test_real_negations_still_work(self):
        from text_analysis import _negated_prefix
        self.assertTrue(_negated_prefix("并未"))
        self.assertTrue(_negated_prefix("没有"))
        self.assertTrue(_negated_prefix("未出"))

    def test_very_good_positive(self):
        """'非常看好' 不再被翻转成否定命中"""
        from text_analysis import _count_with_negation, SENTIMENT_POS
        self.assertGreater(_count_with_negation("非常看好后市", SENTIMENT_POS), 0)


# ============================================================
# 10. 注册表数据修正
# ============================================================
class TestRegistryDataFixes(unittest.TestCase):
    def test_weibao_not_web_com(self):
        from app_registry import APPS
        cfg = APPS["weibao"]
        self.assertNotIn("web.com", cfg.url)
        self.assertEqual(cfg.scrapable, "none")  # 无稳定公开页 → 不爬

    def test_eximbank_https(self):
        from app_registry import APPS
        self.assertTrue(APPS["eximbank"].url.startswith("https://"))


# ============================================================
# 11. vision 图片预处理 P 模式
# ============================================================
class TestPrepareImage(unittest.TestCase):
    def test_p_mode_large_image_ok(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow 未安装")
        from vision_verify import _prepare_image
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "p_mode.png")
            img = Image.new("P", (1600, 1600))
            img.save(p)
            uri = _prepare_image(p)
            self.assertTrue(uri.startswith("data:image/jpeg;base64,"))


# ============================================================
# 12. 备份审查补充修复（plt.close / meta_table / pct 精度）
# ============================================================
# ============================================================
# 13. 存储白名单 + diff 索引等价性
# ============================================================
class TestStorageWhitelist(unittest.TestCase):
    def test_columns_rejects_unknown_table(self):
        from storage import RunStorage
        db = _new_db()
        try:
            st = RunStorage(db)
            with self.assertRaises(ValueError):
                st._columns(st._get_conn(), "runs; DROP TABLE runs")
        finally:
            st.close()
            os.unlink(db)

    def test_query_range_rejects_unknown_table(self):
        from storage import RunStorage
        db = _new_db()
        try:
            st = RunStorage(db)
            with self.assertRaises(ValueError):
                st._query_range("news; DROP", "source_key", None, None, None)
            with self.assertRaises(ValueError):
                st._query_range("news", "source_key; DROP", None, None, None)
        finally:
            st.close()
            os.unlink(db)

    def test_diff_runs_preserved_after_index_refactor(self):
        """预构建索引重构后 diff 结果与逐 app 过滤一致（行为等价回归）"""
        from storage import RunStorage, FrameRecord
        from diff_engine import diff_runs
        db = _new_db()
        try:
            st = RunStorage(db)
            base = st.insert_run("base")
            new = st.insert_run("new")
            for run_id, frame_index, app_key, ocr in (
                (base, 1, "a", "AAA"), (base, 2, "b", "BBB"),
                (new, 1, "a", "AAA"), (new, 2, "b", "完全不同的新文案"), (new, 3, "c", "CCC"),
            ):
                st.bulk_insert_frames(run_id, [FrameRecord(
                    app_key=app_key, app_name=app_key, frame_index=frame_index,
                    ocr_text=ocr, image_path="")])
            diffs = diff_runs(st, base, new)
            types = {(d.app_key, d.change_type) for d in diffs}
            # a: 两 run 同帧同文案 → 无 diff；b: 同帧文案变 → text_changed；c: 新帧 → added
            self.assertNotIn(("a", "text_changed"), types)
            self.assertIn(("c", "frame_added"), types)
            self.assertIn(("b", "text_changed"), types)
        finally:
            st.close()
            os.unlink(db)


class TestBackupReviewFixes(unittest.TestCase):
    def test_meta_info_table_rows_match_data(self):
        """meta_table 行数 = meta_data 长度（加行漏改不再越界崩溃）"""
        from word_exporter import add_meta_info
        try:
            from docx import Document
        except ImportError:
            self.skipTest("python-docx 未安装")
        r = SimpleNamespace(app_name="A", category="C", url="u", timestamp="t",
                            scrapable="full", success=True, error=None,
                            screenshot_path="", notes="", app_key="a")
        doc = Document()
        add_meta_info(doc, r, "SimSun")
        # 找元信息表格（首格为 "APP名称"）
        tables = [t for t in doc.tables if t.rows[0].cells[0].text == "APP名称"]
        self.assertEqual(len(tables), 1)
        self.assertEqual(len(tables[0].rows), 5)

    def test_commentary_pct_rounded_not_truncated(self):
        from commentary_engine import generate_full_commentary

        def fake_classify(name):
            return "股票型" if name.startswith("S") else "货币型"

        def fake_theme(text):
            return ""

        r = SimpleNamespace(app_name="A", app_key="a", category="基金销售",
                            source_type="app", success=True, url="u", scrapable="full",
                            timestamp="t", notes="", carousel_frames=[], text_ads=[],
                            news=[], posts=[], videos=[], page_modules=[])
        r.products = [SimpleNamespace(name="S1"), SimpleNamespace(name="S2"),
                      SimpleNamespace(name="M1")]
        with mock.patch("commentary_engine._classify_product_by_keywords",
                        side_effect=fake_classify), \
             mock.patch("commentary_engine._classify_text_by_keywords",
                        side_effect=fake_theme), \
             mock.patch("commentary_engine.cross_source_summary", return_value={}), \
             mock.patch("commentary_engine.trend_summary", return_value={"highlights": []}):
            out = generate_full_commentary([r], diffs=[])
        text = "\n".join(out.get("highlights", []) or [])
        # 2/3 = 66.7%（round 而非截断 66）
        self.assertIn("66.7", text)


if __name__ == "__main__":
    unittest.main()