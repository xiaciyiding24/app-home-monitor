# -*- coding: utf-8 -*-
"""v11.0 回归测试：全量类别解析 + 广告位归一化 + 横向对比 + 板块 14。

全部使用内存构造的假 ScrapeResult / 临时 SQLite，不启动浏览器、不联网。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

from scraper import (AdSlot, CarouselFrame, ScrapeResult, TextAd, VideoItem)
from ad_slot_extractor import (SLOT_TYPE_CAROUSEL, SLOT_TYPE_TEXT,
                               SLOT_TYPE_VIDEO, build_ad_slots,
                               completeness_summary, enrich_results,
                               normalize_position)
from ad_slot_comparator import (build_slot_matrix, full_ad_slot_report,
                                identify_differences)


# ============================================================================
# helpers
# ============================================================================

def _result(key, name, category="券商", ocr_text="", ad_text="新客专享 限时优惠"):
    r = ScrapeResult(app_key=key, app_name=name, category=category,
                     source_type="app", scrapable="partial", success=True,
                     url=f"https://example.com/{key}")
    if ocr_text:
        r.carousel_frames.append(CarouselFrame(
            frame_index=1, image_path="", image_url=f"https://example.com/{key}/a.jpg",
            page_position="顶部轮播广告区", ocr_text=ocr_text))
    if ad_text:
        r.text_ads.append(TextAd(ad_text=ad_text, page_position="文字广告位"))
    return r


# ============================================================================
# 1. 全量类别解析 / full_market preset
# ============================================================================

class TestFullMarketResolution:

    def test_resolve_sources_accepts_legacy_categories(self):
        import app_registry as ar
        assert len(ar.resolve_sources("第三方销售")) == 6
        assert len(ar.resolve_sources("券商")) == 45
        assert len(ar.resolve_sources("银行")) == 80
        assert len(ar.resolve_sources("基金销售")) == 20

    def test_multi_category_full_composition(self):
        import app_registry as ar
        combined = ar.resolve_sources("第三方销售,券商,银行")
        preset = ar.get_preset_apps("full_market")
        assert len(combined) == 131
        assert set(combined) == set(preset)
        assert ar.resolve_sources("full_market").keys() == combined.keys()

    def test_all_still_returns_every_source(self):
        import app_registry as ar
        assert len(ar.resolve_sources("all")) == ar.source_stats()["total"] == 272

    def test_cli_preset_choices_include_full_market(self):
        src = (SCRIPTS / "run.py").read_text(encoding="utf-8")
        assert '"full_market"' in src
        assert 'choices=["beginner", "fund_sales", "third_party", "internet_finance", "full_market"]' in src


# ============================================================================
# 2. 广告位归一化 / 强度回填 / 完整性
# ============================================================================

class TestAdSlotExtraction:

    def test_position_normalization_is_stable_across_wording(self):
        assert normalize_position("顶部轮播广告区", SLOT_TYPE_CAROUSEL) == "顶部轮播位"
        assert normalize_position("顶部轮播区", SLOT_TYPE_CAROUSEL) == "顶部轮播位"
        assert normalize_position("轮播组件区", SLOT_TYPE_CAROUSEL) == "顶部轮播位"

    def test_build_slots_groups_five_material_types(self):
        r = _result("a", "招商银行", ocr_text="新户开户礼 立即申请")
        r.videos.append(VideoItem(title="理财讲座", ocr_combined="限时优惠"))
        slots = build_ad_slots(r)
        types = {s.slot_type for s in slots}
        assert SLOT_TYPE_CAROUSEL in types
        assert SLOT_TYPE_TEXT in types
        assert SLOT_TYPE_VIDEO in types
        assert all(s.slot_id.startswith("a|") for s in slots)

    def test_enrich_results_fills_carousel_score_and_intent(self):
        r = _result("a", "招商银行", ocr_text="新户开户礼 立即申请")
        assert r.carousel_frames[0].ad_score == 0
        n = enrich_results([r])
        frame = r.carousel_frames[0]
        assert n == len(r.slots) >= 2
        assert frame.ad_score > 0
        assert frame.ad_intent == "拉新"
        carousel = [s for s in r.slots if s.slot_type == SLOT_TYPE_CAROUSEL][0]
        assert carousel.ad_score == frame.ad_score

    def test_completeness_summary(self):
        rs = [_result("a", "A", ocr_text="新户专享"), _result("b", "B")]
        enrich_results(rs)
        summary = completeness_summary(rs)
        assert summary["total_sources"] == 2
        assert summary["sources_with_slots"] == 2
        assert summary["coverage_ratio"] == 1.0
        assert summary["total_slots"] >= 3


# ============================================================================
# 3. 横向对比 / 差异识别
# ============================================================================

class TestAdSlotComparison:

    @pytest.fixture
    def three_institutions(self):
        rs = [
            _result("a", "招商银行", ocr_text="新户开户礼 立即申请"),
            _result("b", "工商银行", ocr_text="稳健理财 查看详情"),
            _result("c", "中信证券", ocr_text="黄金积存 好礼"),
        ]
        enrich_results(rs)
        return rs

    def test_matrix_dimensions(self, three_institutions):
        matrix = build_slot_matrix(three_institutions)
        assert len(matrix["by_institution"]) == 3
        carousel = [r for r in matrix["by_slot"] if r["slot_type"] == SLOT_TYPE_CAROUSEL][0]
        assert carousel["institution_count"] == 3
        assert carousel["avg_ad_score"] > 0
        assert set(carousel["intent_dist"]).issubset({"拉新", "促活", "留存", "挽回", "其他"})
        assert carousel["theme_top"]

    def test_multiple_pages_of_same_slot_count_one_institution(self):
        r = _result("multi", "多页银行", ocr_text="新户开户礼")
        r.carousel_frames.append(CarouselFrame(
            frame_index=2, page_position="顶部轮播广告区", ocr_text="稳健理财",
            page_index=1))
        enrich_results([r])
        matrix = build_slot_matrix([r])
        carousel = [x for x in matrix["by_slot"] if x["slot_type"] == SLOT_TYPE_CAROUSEL][0]
        assert carousel["institution_count"] == 1
        assert carousel["total_items"] == 2

    def test_differences_are_identified(self, three_institutions):
        matrix = build_slot_matrix(three_institutions)
        diffs = identify_differences(matrix)
        kinds = {d["kind"] for d in diffs}
        assert "intensity_gap" in kinds
        assert "intent_divergence" in kinds
        assert all(d["note"] and d["metric"] for d in diffs)

    def test_full_report_is_json_serializable(self, three_institutions):
        report = full_ad_slot_report(three_institutions)
        assert report["institution_count"] == 3
        assert report["slot_count"] >= 2
        assert report["completeness"]["total_sources"] == 3
        assert report["comparability"]
        assert json.loads(json.dumps(report, ensure_ascii=False))["highlights"]

    def test_single_institution_reports_monopoly(self):
        rs = [_result("x", "独家银行", ocr_text="新户开户礼")]
        enrich_results(rs)
        diffs = full_ad_slot_report(rs)["differences"]
        assert any(d["kind"] == "slot_monopoly" for d in diffs)

    def test_empty_input_is_safe(self):
        report = full_ad_slot_report([])
        assert report["by_slot"] == []
        assert report["differences"] == []
        assert report["institution_count"] == 0


# ============================================================================
# 4. 存储：ad_slots 表
# ============================================================================

class TestAdSlotStorage:

    def test_save_results_writes_ad_slots_and_scores(self, tmp_path):
        from storage import RunStorage, save_results_to_storage
        db = RunStorage(str(tmp_path / "slots.db"))
        run_id = db.insert_run("test", note="v11")
        rs = [_result("a", "招商银行", ocr_text="新户开户礼 立即申请")]
        enrich_results(rs)
        counts = save_results_to_storage(db, run_id, rs)
        assert counts["ad_slots"] == len(rs[0].slots)
        rows = db._get_conn().execute("SELECT * FROM ad_slots WHERE run_id=?", (run_id,)).fetchall()
        assert len(rows) == counts["ad_slots"]
        assert json.loads(rows[0]["ad_text_samples"])
        frames = db.get_frames(run_id)
        assert frames[0]["ad_score"] > 0
        assert frames[0]["ad_intent"] == "拉新"


    def test_ad_slots_persist_and_frames_scores_are_written(self, tmp_path):
        from storage import RunStorage, save_results_to_storage
        db = RunStorage(str(tmp_path / "v11.db"))
        run_id = db.insert_run("test-full", note="v11 unified")
        rs = [_result("a", "招商银行", ocr_text="新户开户礼 立即申请"),
              _result("b", "工商银行", ocr_text="稳健理财 查看详情")]
        enrich_results(rs)
        counts = save_results_to_storage(db, run_id, rs)
        assert counts["ad_slots"] == sum(len(r.slots) for r in rs) > 0
        rows = db._get_conn().execute("SELECT * FROM ad_slots WHERE run_id=?", (run_id,)).fetchall()
        assert len(rows) == counts["ad_slots"]
        assert {dict(r)["slot_type"] for r in rows} >= {SLOT_TYPE_CAROUSEL, SLOT_TYPE_TEXT}
        frames = db.get_frames(run_id, "a")
        assert frames and frames[0]["ad_score"] > 0


# ============================================================================
# 5. Word 板块 14
# ============================================================================

class TestAdSlotWordSection:

    def test_section_renders_matrix_diff_and_chart(self, tmp_path):
        from word_exporter import create_word_report
        from docx import Document
        rs = [
            _result("a", "招商银行", ocr_text="新户开户礼 立即申请"),
            _result("b", "工商银行", ocr_text="稳健理财 查看详情"),
        ]
        enrich_results(rs)
        report = full_ad_slot_report(rs)
        report["completeness"] = completeness_summary(rs)
        out = tmp_path / "report.docx"
        create_word_report(rs, str(out), str(SCRIPTS.parent / "assets" / "fonts"),
                           embed_fonts=False, with_trend=False, commentary={},
                           ad_slot_report=report)
        doc = Document(str(out))
        text = "\n".join(p.text for p in doc.paragraphs)
        assert "十四、广告位横向对比分析" in text
        assert "14.2 广告位 × 机构对比矩阵" in text
        assert "14.3 差异识别" in text
        assert len(doc.inline_shapes) >= 1
