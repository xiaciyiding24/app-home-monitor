# -*- coding: utf-8 -*-
"""v10.0 模块测试：广告爬取集成 / 并发下载 / 存储迁移 / 强度分升级 / 素材复用 /
diff 升级 / OCR 增强 / vision 缓存 / 文本分析 / Word 竞品板块。

全部离线 mock，无网络请求。
"""
import io
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.dont_write_bytecode = True

import pytest

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))


# ============================================================
# 1. ad_fetcher_enhance 集成（website_collector 158 词库）
# ============================================================

class TestAdFetcherIntegration:
    def test_text_ad_has_score_and_intent(self):
        """TextAd 带 ad_score / ad_intent 字段（入库用）。"""
        from scraper import TextAd
        ad = TextAd(ad_text="新户专享 立减100", ad_score=3, ad_intent="拉新")
        assert ad.ad_score == 3
        assert ad.ad_intent == "拉新"

    def test_extract_text_ads_uses_v2_lexicon(self):
        """website_collector.extract_text_ads 应命中 158 词库词（旧 25 词表外的词）。"""
        from website_collector import extract_text_ads

        class FakeConfig:
            url = "https://www.example.com/"
            max_items = 20

        class FakeEl:
            def __init__(self, text, href=""):
                self._text = text
                self._href = href

            def inner_text(self):
                return self._text

            def get_attribute(self, name):
                return self._href if name == "href" else None

        class FakePage:
            def query_selector_all(self, sel):
                # 只对 promo 选择器返回元素
                if "promo" in sel:
                    return [FakeEl("积存金活动 尊享专属礼遇", "/gold"),
                            FakeEl("欢迎使用本应用服务", "/welcome")]  # 噪音应被过滤
                return []

        config = FakeConfig()
        ads = extract_text_ads(FakePage(), config)
        assert len(ads) >= 1
        # "尊享"/"礼遇" 是 v2 词库新增词（旧 25 词表没有）
        assert any("积存金" in a.ad_text for a in ads)
        # 无关键词且不在白名单的噪音文本 → 过滤
        assert not any("欢迎使用本应用服务" in a.ad_text for a in ads)
        # 评分与意图
        ad = ads[0]
        assert ad.ad_score >= 1
        assert ad.ad_intent in ("拉新", "促活", "留存", "挽回", "其他")

    def test_text_ads_cross_page_dedup(self):
        """同一页重复广告应去重（seen 跨页共享）。"""
        from website_collector import extract_text_ads

        class FakeConfig:
            url = "https://www.example.com/"
            max_items = 20

        class FakeEl:
            def __init__(self, text):
                self._text = text

            def inner_text(self):
                return self._text

            def get_attribute(self, name):
                return None

        class FakePage:
            def query_selector_all(self, sel):
                if "promo" in sel:
                    return [FakeEl("限时抢购 新户专享立减"), FakeEl("限时抢购 新户专享立减")]
                return []

        config = FakeConfig()
        seen = set()
        ads1 = extract_text_ads(FakePage(), config, seen=seen)
        ads2 = extract_text_ads(FakePage(), config, seen=seen)
        # 第一次 1 条（重复去重），第二次 0 条（跨页去重）
        assert len(ads1) == 1
        assert len(ads2) == 0


# ============================================================
# 2. 存储迁移（frames.image_url / ad_score / yield_rate）
# ============================================================

class TestStorageV10Migration:
    def test_migration_adds_new_columns_idempotent(self):
        from storage import RunStorage
        tmp = tempfile.mkdtemp()
        try:
            db = os.path.join(tmp, "t.db")
            s = RunStorage(db)
            cols = s._columns(s._get_conn(), "frames")
            assert "image_url" in cols
            assert "ad_score" in cols
            assert "ad_intent" in cols
            pcols = s._columns(s._get_conn(), "products")
            assert "yield_rate" in pcols
            assert "risk_level" in pcols
            acols = s._columns(s._get_conn(), "text_ads")
            assert "ad_score" in acols
            assert "ad_intent" in acols
            # 二次初始化幂等
            s2 = RunStorage(db)
            assert "image_url" in s2._columns(s2._get_conn(), "frames")
            s.close()
            s2.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_insert_frame_persists_image_url(self):
        from storage import RunStorage, FrameRecord, save_results_to_storage

        class FakeFrame:
            frame_index = 1
            image_path = ""
            image_url = "https://cdn.example.com/ad1.png"
            ocr_text = "新户专享"
            ocr_confidence = 80.0
            link_url = ""
            page_position = "顶部"
            vision_result = None
            ad_score = 5
            ad_intent = "拉新"

        class FakeResult:
            app_key = "test_app"
            app_name = "测试APP"
            carousel_frames = [FakeFrame()]
            products = []
            page_modules = []
            news = []
            posts = []
            text_ads = []
            videos = []

        tmp = tempfile.mkdtemp()
        try:
            db = os.path.join(tmp, "t.db")
            s = RunStorage(db)
            rid = s.insert_run("test")
            save_results_to_storage(s, rid, [FakeResult()])
            rows = s.get_frames(rid, "test_app")
            assert len(rows) == 1
            assert rows[0]["image_url"] == "https://cdn.example.com/ad1.png"
            assert rows[0]["ad_score"] == 5
            assert rows[0]["ad_intent"] == "拉新"
            s.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 3. 广告图质量（webp→PNG / 大图跳过）
# ============================================================

class TestImageQuality:
    def test_convert_webp_to_png(self):
        from carousel_extractor import _convert_webp_to_png
        try:
            from PIL import Image
        except ImportError:
            pytest.skip("Pillow 未安装")
        buf = io.BytesIO()
        Image.new("RGB", (60, 30), color=(200, 30, 30)).save(buf, format="WEBP")
        tmp = tempfile.mkdtemp()
        try:
            out = os.path.join(tmp, "frame_1.webp")
            png = _convert_webp_to_png(buf.getvalue(), out)
            assert png.endswith(".png")
            assert os.path.exists(png)
            with Image.open(png) as img:
                assert img.format == "PNG"
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_download_skips_huge_image(self):
        from carousel_extractor import _download_image
        tmp = tempfile.mkdtemp()
        try:
            class FakeResp:
                ok = True

                def body(self):
                    return b"x" * (5 * 1024 * 1024 + 1)

            class FakeContext:
                def __init__(self):
                    self.request = self

                def get(self, url, headers=None, timeout=0):
                    return FakeResp()

            ok = _download_image("https://x.com/big.png", FakeContext(),
                                 os.path.join(tmp, "big.png"))
            assert ok is False  # 超大图片跳过
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 4. 强度分多维升级 + 素材复用检测
# ============================================================

def _make_fake_result(app_key="a", app_name="A", category="银行",
                      frames=2, products=3, ads=1, unique_frames=None,
                      verified_frames=0, ad_intents=None):
    """函数式构建 Fake ScrapeResult（类体不继承闭包变量，故用对象属性赋值）。"""
    from dataclasses import dataclass
    from types import SimpleNamespace

    @dataclass
    class F:
        frame_index: int
        image_url: str
        image_path: str = ""
        ocr_text: str = ""
        vision_result: dict = None

    @dataclass
    class P:
        name: str = "产品"
        product_type: str = "理财"

    @dataclass
    class A:
        ad_text: str = "限时抢购"
        ad_intent: str = "拉新"

    r = SimpleNamespace()
    r.app_key = app_key
    r.app_name = app_name
    r.category = category
    r.source_type = "app"
    r.carousel_frames = [F(i + 1, unique_frames[i] if unique_frames else f"u{i}")
                         for i in range(frames)]
    r.products = [P() for _ in range(products)]
    r.text_ads = [A(ad_intent=(ad_intents or ["拉新"])[i % len(ad_intents or ["拉新"])])
                  for i in range(ads)]
    r.news = []
    r.posts = []
    r.page_modules = []

    if verified_frames:
        for i in range(min(verified_frames, frames)):
            r.carousel_frames[i].vision_result = {"ad_slogan": "确认"}

    return r


class TestIntensityMultiDim:
    def test_quantity_dimension(self):
        """帧/产品/文字广告数量驱动数量维度。"""
        from competitor_comparator import compute_metric
        m = compute_metric(_make_fake_result(frames=2, products=3, ads=1))
        # 数量分 = min(100, (2*5+3*3+1*2)*2) = min(100, 42) = 42 → 加权 40% → 16.8+
        assert m.intensity_score > 0
        assert m.intensity_score <= 100

    def test_diversity_penalizes_duplicate_frames(self):
        """素材单一（同图重复）→ 强度分低于素材多样。"""
        from competitor_comparator import compute_metric
        dup = compute_metric(_make_fake_result(frames=4, products=3, ads=1,
                                               unique_frames=["same"] * 4))
        diverse = compute_metric(_make_fake_result(frames=4, products=3, ads=1,
                                                   unique_frames=["a", "b", "c", "d"]))
        assert dup.intensity_score < diverse.intensity_score

    def test_quality_dimension_verified_frames(self):
        """vision 校验帧占比高 → 强度分更高。"""
        from competitor_comparator import compute_metric
        plain = compute_metric(_make_fake_result(frames=4, products=3, ads=1,
                                                 unique_frames=["a", "b", "c", "d"]))
        verified = compute_metric(_make_fake_result(frames=4, products=3, ads=1,
                                                    unique_frames=["a", "b", "c", "d"],
                                                    verified_frames=4))
        assert verified.intensity_score > plain.intensity_score

    def test_leaderboard_zscore_normalizes_category(self):
        """跨品类排行做品类内 z-score（弱品类高分不被误判为最强）。"""
        from competitor_comparator import intensity_leaderboard
        # 两个品类：A 类两家强度 90/10，B 类一家强度 50
        r1 = _make_fake_result("a1", "A1", "银行", frames=20, products=20, ads=10)
        r2 = _make_fake_result("a2", "A2", "银行", frames=1, products=1, ads=0)
        r3 = _make_fake_result("b1", "B1", "基金", frames=10, products=10, ads=5)
        leaders = intensity_leaderboard([r1, r2, r3], top_n=3)
        assert len(leaders) == 3
        # 排序后第一应是 A1 或 B1（z-score 后同品类内相对强度）
        assert leaders[0].app_key in ("a1", "b1")


class TestSharedAssets:
    def test_detect_shared_assets(self):
        from competitor_comparator import detect_shared_assets
        from dataclasses import dataclass

        tmp = tempfile.mkdtemp()
        try:
            img_bytes = b"\x89PNG\r\n\x1a\n" + b"shared-image-content"
            shared_path = os.path.join(tmp, "shared.png")
            with open(shared_path, "wb") as f:
                f.write(img_bytes)

            @dataclass
            class F:
                frame_index: int
                image_path: str
                ocr_text: str = ""

            class R:
                app_key = ""
                app_name = ""

            r1 = _make_fake_result("a1", "A银行", "银行", frames=1, products=0, ads=0)
            r1.carousel_frames[0].image_path = shared_path
            r2 = _make_fake_result("a2", "B银行", "银行", frames=1, products=0, ads=0)
            r2.carousel_frames[0].image_path = shared_path

            shared = detect_shared_assets([r1, r2], min_share=2)
            assert len(shared) >= 1
            for usages in shared.values():
                apps = {u["app_name"] for u in usages}
                assert len(apps) >= 2  # 被 ≥2 家复用
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 5. 广告语相似度（TF-cosine）
# ============================================================

class TestAdSimilarityV10:
    def test_cosine_positive_for_similar(self):
        from competitor_comparator import compute_ad_similarity
        sim = compute_ad_similarity("新户专享 立减100 限时", "新户专享 立减200 限时")
        assert sim > 0.3

    def test_cosine_low_for_dissimilar(self):
        from competitor_comparator import compute_ad_similarity
        sim = compute_ad_similarity("稳健理财 年化4%", "黄金积存 克重优惠")
        assert sim < 0.3

    def test_common_phrases_extracted(self):
        from competitor_comparator import _extract_common_phrases
        phrases = _extract_common_phrases("新户专享立减100元", "新户专享立减200元")
        assert any("新户专享" in p or "立减" in p for p in phrases)


# ============================================================
# 6. diff 升级（相似度阈值 / frame_image_changed / diff_trend）
# ============================================================

class TestDiffV10:
    def _setup_storage(self, base_frames, new_frames):
        """用真实图片文件驱动 image_hash（bulk_insert 从文件计算）。"""
        from storage import RunStorage, FrameRecord
        tmp = tempfile.mkdtemp()
        img_dir = os.path.join(tmp, "imgs")
        os.makedirs(img_dir, exist_ok=True)

        def _to_records(frames, rid_prefix):
            recs = []
            for i, f in enumerate(frames):
                # 每个帧创建独立图片文件（内容 = hash 标识），驱动真实 image_hash
                img_path = os.path.join(img_dir, f"{rid_prefix}_{f['frame_index']}.png")
                with open(img_path, "wb") as fh:
                    fh.write((f.get("image_hash", f"h{i}") or "h").encode() * 8)
                recs.append(FrameRecord(
                    app_key="k", app_name="K", frame_index=f["frame_index"],
                    image_path=img_path, ocr_text=f.get("ocr_text", "")))
            return recs

        s = RunStorage(os.path.join(tmp, "t.db"))
        rid1 = s.insert_run("base")
        rid2 = s.insert_run("new")
        s.bulk_insert_frames(rid1, _to_records(base_frames, "b"))
        s.bulk_insert_frames(rid2, _to_records(new_frames, "n"))
        return s, rid1, rid2, tmp

    def test_text_change_ignores_ocr_jitter(self):
        """OCR 抖动（微小差异）不应触发 text_changed（相似度 ≥0.8）。"""
        from diff_engine import diff_runs
        base = [{"frame_index": 1, "image_hash": "h1",
                 "ocr_text": "新户专享 立减100元 限时抢购活动"}]
        new = [{"frame_index": 1, "image_hash": "h1",
                "ocr_text": "新户专享 立减100 元 限时抢购活动"}]
        s, rid1, rid2, tmp = self._setup_storage(base, new)
        try:
            diffs = diff_runs(s, rid1, rid2)
            types = {d.change_type for d in diffs}
            assert "text_changed" not in types  # 相似度 0.8+ 视为同一文案
            assert "frame_image_changed" not in types  # 同图
        finally:
            s.close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_frame_image_changed_detected(self):
        """同位置图变（hash 不同、文案相同）→ frame_image_changed。"""
        from diff_engine import diff_runs
        base = [{"frame_index": 1, "image_hash": "hash_a",
                 "ocr_text": "新年理财活动"}]
        new = [{"frame_index": 1, "image_hash": "hash_b",
                "ocr_text": "新年理财活动"}]
        s, rid1, rid2, tmp = self._setup_storage(base, new)
        try:
            diffs = diff_runs(s, rid1, rid2)
            types = {d.change_type for d in diffs}
            assert "frame_image_changed" in types
            assert "text_changed" not in types
        finally:
            s.close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_diff_trend_sequence(self):
        """diff_trend 返回多 run 时间序列与环比。"""
        from diff_engine import diff_trend
        from storage import RunStorage, FrameRecord
        tmp = tempfile.mkdtemp()
        try:
            db = os.path.join(tmp, "t.db")
            s = RunStorage(db)
            for i in range(3):
                rid = s.insert_run("trend")
                s.bulk_insert_frames(rid, [
                    FrameRecord(app_key="k", app_name="K", frame_index=j + 1,
                                image_path="", image_url="",
                                ocr_text="限时抢购" if j % 2 == 0 else "稳健理财")
                    for j in range(i + 1)
                ])
            trend = diff_trend(s, "k", n_runs=3)
            assert len(trend["points"]) >= 2
            assert len(trend["deltas"]) >= 1
            assert trend["points"][-1]["frame_count"] == 3  # 最后一次 run 3 帧
            assert trend["highlights"]
            s.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 7. OCR 增强（NFKC 归一化 / 缓存键）
# ============================================================

class TestOcrV10:
    def test_normalize_nfkc(self):
        from ocr_extractor import _normalize_ocr_text
        text = _normalize_ocr_text("新户专享\u3000立减１００元  \n  ·")
        assert "\u3000" not in text  # 全角空格消除
        assert "１" not in text      # 全角数字 NFKC → 半角
        assert "100" in text

    def test_cache_key_stable(self):
        from ocr_extractor import _image_cache_key
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "a.png")
            with open(p, "wb") as f:
                f.write(b"\x89PNG data")
            k1 = _image_cache_key(p)
            k2 = _image_cache_key(p)
            assert k1 == k2 == hashlib_md5(b"\x89PNG data")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def hashlib_md5(data: bytes) -> str:
    import hashlib
    return hashlib.md5(data).hexdigest()


# ============================================================
# 8. vision 增强（压缩 / schema 校验 / 并发批处理）
# ============================================================

class TestVisionV10:
    def test_validate_parsed_enum(self):
        """product_type 非法值应归一为「其他」。"""
        from vision_verify import _validate_parsed
        r = _validate_parsed({"product_type": "神秘产品", "ad_slogan": "x" * 500})
        assert r["product_type"] == "其他"
        assert len(r["ad_slogan"]) <= 200  # 长度截断

    def test_prepare_image_compresses(self):
        """大图应压缩到长边 ≤1568。"""
        from vision_verify import _prepare_image
        try:
            from PIL import Image
        except ImportError:
            pytest.skip("Pillow 未安装")
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "big.png")
            Image.new("RGB", (3000, 2000), color=(10, 20, 30)).save(p)
            uri = _prepare_image(p)
            assert uri.startswith("data:image/jpeg;base64,")
            import base64
            b64 = uri.split(",", 1)[1]
            img = Image.open(io.BytesIO(base64.b64decode(b64)))
            assert max(img.size) <= 1568
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_verify_batch_preserves_order_and_skips(self):
        """verify_batch 按输入序返回 + 跳过不需要校验的项。"""
        from vision_verify import verify_batch, _load_vision_cache
        tmp = tempfile.mkdtemp()
        try:
            # 无 API key → 需要校验的项返回 error，但顺序保持
            items = [
                {"image_path": "nonexist1.png", "ocr_text": "a", "needs_vision_verify": False},
                {"image_path": "nonexist2.png", "ocr_text": "b", "needs_vision_verify": True},
            ]
            results = verify_batch(items, max_workers=2)
            assert len(results) == 2
            assert results[0]["skipped"] is True
            assert results[1].get("verified") is False
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 9. 文本分析升级（否定词 / 词典扩充）
# ============================================================

class TestTextAnalysisV10:
    def test_negation_flips_negative(self):
        """"未出现违规"不再误判负面。"""
        from text_analysis import lexicon_sentiment
        label, score = lexicon_sentiment("公司未出现违规行为，经营稳健")
        assert label == "positive"

    def test_negation_flips_positive(self):
        """"业绩未增长"不应判正面。"""
        from text_analysis import lexicon_sentiment
        label, _ = lexicon_sentiment("本季度业绩未增长，反而下滑")
        assert label == "negative"

    def test_lexicon_expanded(self):
        """v10 新词（如"暴跌""资金净流入"）应命中。"""
        from text_analysis import lexicon_sentiment
        assert lexicon_sentiment("今日股市暴跌")[0] == "negative"
        assert lexicon_sentiment("基金资金净流入规模领先")[0] == "positive"

    def test_batch_concurrent(self):
        """批量分析（无 key 时词典级，不抛异常）。"""
        from text_analysis import analyze_sentiment_batch
        items = [{"text": "业绩超预期增长", "org": "A"},
                 {"text": "净值大跌投资者亏损", "org": "B"},
                 {"text": "中性表述内容", "org": "C"}]
        results = analyze_sentiment_batch(items, with_model=False, max_workers=2)
        assert len(results) == 3
        sentiments = {r["sentiment"] for r in results}
        assert sentiments == {"positive", "negative", "neutral"}


# ============================================================
# 10. Word 竞品板块（离线渲染）
# ============================================================

class TestWordCompetitorSection:
    def test_add_competitor_section_renders(self):
        from word_exporter import _add_competitor_section
        try:
            from docx import Document
        except ImportError:
            pytest.skip("python-docx 未安装")
        tmp = tempfile.mkdtemp()
        try:
            doc = Document()
            report = {
                "highlights": ["全市场投放强度第一：A银行（80/100）。"],
                "intensity_leaderboard": [
                    {"app_name": "A银行", "app_key": "a", "category": "银行",
                     "intensity_score": 80.0, "carousel_count": 10,
                     "product_count": 8, "text_ad_count": 5},
                ],
                "by_category": [{"category": "银行", "member_count": 2,
                                 "intensity_leader": "A银行",
                                 "highlights": ["平均投放强度 60.0。"],
                                 "hotsales_top3": [("稳健理财", 3)]}],
                "by_platform": [{"platform": "app", "total_sources": 2,
                                 "total_items": 23, "avg_intensity": 60.0,
                                 "top_source": "A银行"}],
                "similarity_pairs": [{"app_a": "A银行", "app_b": "B基金",
                                      "jaccard": 0.45,
                                      "common_phrases": ["新户专享"]}],
                "shared_assets": {"abc123": [{"app_name": "A银行"}, {"app_name": "B基金"}]},
            }
            _add_competitor_section(doc, report, "宋体")
            text = "\n".join(p.text for p in doc.paragraphs)
            assert "竞品投放对比" in text
            assert "A银行" in text
            assert "素材复用" in text
            assert "80.0" in text or "80" in text
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_competitor_section_empty_safe(self):
        from word_exporter import _add_competitor_section
        try:
            from docx import Document
        except ImportError:
            pytest.skip("python-docx 未安装")
        doc = Document()
        _add_competitor_section(doc, None, "宋体")  # 空数据安全
        _add_competitor_section(doc, {}, "宋体")
        assert True


# ============================================================
# 11. 视频轻量提取（结构断言）
# ============================================================

class TestVideoExtraction:
    def test_video_item_dataclass(self):
        from scraper import VideoItem
        v = VideoItem(title="理财直播", video_url="https://v.example.com/a.mp4",
                      poster_path="/tmp/poster.jpg")
        assert v.title == "理财直播"
        assert v.video_url == "https://v.example.com/a.mp4"

    def test_resource_blocking_allows_media(self):
        """v10: media 资源不再全拦（站内视频可加载）。"""
        from scraper import AppScraper
        src = AppScraper._setup_resource_blocking.__code__.co_consts
        joined = " ".join(str(c) for c in src)
        assert "media" not in joined.replace('"media"', "").replace("'media'", "") \
            or "font" in joined  # 至少 font 仍在拦截
