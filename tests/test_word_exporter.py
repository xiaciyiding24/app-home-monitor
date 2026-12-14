# -*- coding: utf-8 -*-
"""test_word_exporter.py - 验证 4 板块 Word 生成 + zipfile 重开"""
import os
import sys
import zipfile
import tempfile
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from scraper import Product, CarouselFrame, ScrapeResult
from word_exporter import create_word_report


@pytest.fixture
def output_dir():
    with tempfile.TemporaryDirectory() as d:
        yield d


@pytest.fixture
def sample_results():
    """构造 3 家 APP 的 fake 结果：full / partial / none"""
    r1 = ScrapeResult(
        app_key="tiantian_fund", app_name="天天基金", category="基金销售",
        url="https://fund.eastmoney.com/", scrapable="full",
        timestamp="2026-07-30 18:00", success=True,
        products=[Product(name="基金A", product_type="基金", page_position="首页推荐")],
        carousel_frames=[CarouselFrame(frame_index=1, image_path="", ocr_text="新年理财", ocr_confidence=85.0, link_url="https://a.com")],
        page_positions=["顶部轮播区"],
    )
    r2 = ScrapeResult(
        app_key="jd_finance", app_name="京东金融", category="第三方销售",
        url="https://m.jr.jd.com/", scrapable="partial",
        timestamp="2026-07-30 18:00", success=True,
        products=[], carousel_frames=[], page_positions=[],
    )
    r3 = ScrapeResult(
        app_key="ant_fortune", app_name="蚂蚁财富", category="第三方销售",
        url="https://www.antfortune.com/", scrapable="none",
        timestamp="2026-07-30 18:00", success=False, error="无公开Web",
    )
    return [r1, r2, r3]


def test_create_word_report_succeeds(sample_results, output_dir):
    out = os.path.join(output_dir, "test.docx")
    path = create_word_report(sample_results, out, "assets/fonts", embed_fonts=True)
    assert os.path.exists(path)
    assert os.path.getsize(path) > 10000  # 至少 10KB


def test_word_is_valid_zip(sample_results, output_dir):
    """docx 应是合法 zip"""
    out = os.path.join(output_dir, "test.docx")
    create_word_report(sample_results, out, "assets/fonts", embed_fonts=True)
    with zipfile.ZipFile(out) as z:
        names = z.namelist()
        assert "[Content_Types].xml" in names
        assert "word/document.xml" in names


def test_word_has_4_sections(sample_results, output_dir):
    """4 板块标题应全在"""
    from docx import Document
    out = os.path.join(output_dir, "test.docx")
    create_word_report(sample_results, out, "assets/fonts", embed_fonts=True)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    for section in ["Banner 汇总清单", "页面模块", "采集元信息", "对比趋势"]:
        assert section in text, f"missing section: {section}"


def test_word_contains_all_apps(sample_results, output_dir):
    from docx import Document
    out = os.path.join(output_dir, "test.docx")
    create_word_report(sample_results, out, "assets/fonts", embed_fonts=True)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    assert "天天基金" in text
    assert "京东金融" in text
    assert "蚂蚁财富" in text


def test_word_has_manual_hint_for_none_app(sample_results, output_dir):
    from docx import Document
    out = os.path.join(output_dir, "test.docx")
    create_word_report(sample_results, out, "assets/fonts", embed_fonts=True)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    assert "手动补充" in text or "手动截图" in text


def test_word_with_trend_section(sample_results, output_dir):
    """板块 4 应能用 diffs 入参渲染"""
    from docx import Document
    from diff_engine import DiffItem
    diffs = [
        DiffItem("tiantian_fund", "天天基金", "text_changed",
                 "第 1 帧文案变化：旧 → 新"),
    ]
    out = os.path.join(output_dir, "trend.docx")
    create_word_report(sample_results, out, "assets/fonts",
                      embed_fonts=True, with_trend=True, diffs=diffs)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    assert "变化摘要" in text
    assert "广告语变化" in text or "text_changed" in text
    assert "天天基金" in text


def test_word_with_empty_trend(sample_results, output_dir):
    """无 diffs 时第 4 板块应不报错"""
    out = os.path.join(output_dir, "empty_trend.docx")
    path = create_word_report(sample_results, out, "assets/fonts",
                              embed_fonts=True, with_trend=True, diffs=[])
    assert os.path.exists(path)


def test_word_disabled_trend(sample_results, output_dir):
    """with_trend=False 时第 4 板块应不出现"""
    from docx import Document
    out = os.path.join(output_dir, "no_trend.docx")
    create_word_report(sample_results, out, "assets/fonts",
                      embed_fonts=True, with_trend=False)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    # 不应有"详细变化列表"
    assert "详细变化列表" not in text


# ============================================================
# 板块 5「自动点评」（v7.4 新增能力，v7.5 补上测试）
# ============================================================

def test_word_has_5_sections(sample_results, output_dir):
    """5 板块标题应全在（v7.4 加了板块 5 却一直没测）"""
    from docx import Document
    out = os.path.join(output_dir, "five.docx")
    create_word_report(sample_results, out, "assets/fonts", embed_fonts=True)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    for section in ["Banner 汇总清单", "页面模块", "采集元信息",
                    "对比趋势", "自动点评"]:
        assert section in text, f"missing section: {section}"


def test_word_commentary_subsections(sample_results, output_dir):
    """板块 5 的 6 个子节应全部渲染"""
    from docx import Document
    out = os.path.join(output_dir, "commentary.docx")
    create_word_report(sample_results, out, "assets/fonts", embed_fonts=True)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    for sub in ["人话要点", "推广热点分布", "推荐产品类型分布",
                "同类别横向对比", "趋势型点评", "LLM 整页点评"]:
        assert sub in text, f"缺子节: {sub}"


def test_word_commentary_auto_generated(sample_results, output_dir):
    """不传 commentary 时应自动调 commentary_engine 生成，而非留空"""
    from docx import Document
    out = os.path.join(output_dir, "auto_comment.docx")
    create_word_report(sample_results, out, "assets/fonts", embed_fonts=True)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    # 统计型点评必然会写出覆盖的 APP 家数
    assert "家金融 APP" in text, "自动点评未生成统计要点"


def test_word_commentary_accepts_explicit_dict(sample_results, output_dir):
    """显式传入 commentary 时应使用传入内容"""
    from docx import Document
    from commentary_engine import generate_full_commentary
    out = os.path.join(output_dir, "explicit_comment.docx")
    commentary = generate_full_commentary(sample_results, diffs=[], with_llm=False)
    create_word_report(sample_results, out, "assets/fonts",
                       embed_fonts=True, commentary=commentary)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    assert "自动点评" in text


def test_word_commentary_with_module_diffs(sample_results, output_dir):
    """v7.5 新增的模块 diff 类型应能渲染成中文，不暴露英文 key"""
    from docx import Document
    from diff_engine import DiffItem
    diffs = [
        DiffItem("tiantian_fund", "天天基金", "module_added",
                 "新增页面模块：新客礼包（卡片）"),
        DiffItem("tiantian_fund", "天天基金", "module_removed",
                 "消失页面模块：基金（标签页）"),
        DiffItem("tiantian_fund", "天天基金", "module_changed",
                 "模块「活动」跳转地址变化：/a → /b"),
    ]
    out = os.path.join(output_dir, "module_diff.docx")
    create_word_report(sample_results, out, "assets/fonts",
                       embed_fonts=True, with_trend=True, diffs=diffs)
    d = Document(out)
    text = "\n".join(p.text for p in d.paragraphs)
    assert "新增页面模块" in text
    assert "消失页面模块" in text
    assert "页面模块跳转变化" in text
    assert "module_added" not in text, "不应暴露英文 change_type"


def test_word_commentary_empty_results(output_dir):
    """空结果时板块 5 不应崩"""
    out = os.path.join(output_dir, "empty_comment.docx")
    path = create_word_report([], out, "assets/fonts", embed_fonts=False)
    assert os.path.exists(path)
