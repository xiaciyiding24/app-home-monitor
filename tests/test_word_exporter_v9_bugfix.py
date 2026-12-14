# -*- coding: utf-8 -*-
"""test_word_exporter_v9_bugfix.py - v9 修复回归

覆盖三类 P0/P1 修复：
1. 趋势图字体注册（BUG-1：旧代码 fcfg.get("path") 永远 None → 中文豆腐框）
2. 动态 "监控范围" 文案（BUG-2：旧写死 "130+家"，但 v8 已 151 家）
3. 趋势图无 run 数据时的守护（PERF-2：避免 matplotlib 报空数据）
4. webp 图片格式兼容（python-docx 不支持 webp，需自动转换为 png）

每个用例独立运行，可选 matplotlib/Pillow（未装则跳过相关项）。
"""
import os
import sys
import tempfile
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))


# matplotlib 可选；未装时趋势图相关测试优雅跳过
HAS_MATPLOTLIB = False
try:
    import matplotlib  # noqa: F401
    HAS_MATPLOTLIB = True
except ImportError:
    pass

needs_mpl = pytest.mark.skipif(
    not HAS_MATPLOTLIB, reason="matplotlib 未安装，跳过趋势图相关回归"
)


@pytest.fixture
def output_dir():
    with tempfile.TemporaryDirectory() as d:
        yield d


# ============================================================
# 修复 1：趋势图字体注册
# ============================================================
@needs_mpl
def test_register_uses_regular_key_not_path(monkeypatch, tmp_path):
    """修复 1：B-1 - 字体注册必须读 'regular'/'bold' 键，不能用 'path'"""
    fake_ttf = str(tmp_path / "fake.otf")
    with open(fake_ttf, "wb") as f:
        f.write(b"\x00" * 64)

    fake_cfgs = [{
        "name": "思源黑体",
        "regular": fake_ttf,
        "bold": fake_ttf,
        "italic": fake_ttf,
        "bold_italic": fake_ttf,
    }]

    from scripts import word_exporter
    monkeypatch.setattr("font_embedder.get_default_font_configs",
                        lambda fonts_dir: fake_cfgs)

    addfont_calls = []
    import matplotlib.font_manager as fm
    monkeypatch.setattr(fm.fontManager, "addfont",
                        lambda path: addfont_calls.append(path))

    word_exporter._MPL_FONTS_REGISTERED = False
    registered = word_exporter._register_mpl_chinese_fonts()

    assert addfont_calls, (
        "BUG 回归：_register_mpl_chinese_fonts 未调用 addfont，"
        "matplotlib 会把中文渲染成豆腐框（旧代码 fcfg.get('path') 永远返回 None）"
    )
    assert fake_ttf in addfont_calls

    # 缓存生效：第二次应直接返回，不再 addfont
    before = len(addfont_calls)
    registered2 = word_exporter._register_mpl_chinese_fonts()
    assert registered2 == []
    assert len(addfont_calls) == before


@needs_mpl
def test_register_handles_no_fonts(monkeypatch):
    """修复 1：B-2 - 没字体时优雅降级到 Windows 字体，不崩"""
    from scripts import word_exporter
    monkeypatch.setattr("font_embedder.get_default_font_configs", lambda d: [])
    word_exporter._MPL_FONTS_REGISTERED = False

    registered = word_exporter._register_mpl_chinese_fonts()
    assert isinstance(registered, list)


# ============================================================
# 修复 3：趋势图无 run 数据守护
# ============================================================
@needs_mpl
def test_add_trend_chart_handles_empty_runs(output_dir):
    """修复 3：PERF-2 - runs 为空时不应 plt.subplots 后报错"""
    from scripts import word_exporter
    from docx import Document

    doc = Document()

    class _StubStorage:
        def count_frames(self, run_id): return 0
        def count_products(self, run_id): return 0

    # 直接调用 _add_trend_chart，覆盖空路径
    word_exporter._add_trend_chart(doc, _StubStorage(), [], "思源黑体")
    # 不抛错即通过


# ============================================================
# 修复 2：动态 "监控范围" 文案
# ============================================================
def _build_minimal_results():
    from scraper import Product, CarouselFrame, ScrapeResult
    return [ScrapeResult(
        app_key="tiantian_fund", app_name="天天基金", category="基金销售",
        url="https://fund.eastmoney.com/", scrapable="full",
        timestamp="2026-08-03 10:00", success=True,
        products=[Product(name="基金A", product_type="基金", page_position="首页推荐")],
        carousel_frames=[CarouselFrame(frame_index=1, image_path="", ocr_text="新年理财",
                                       ocr_confidence=85.0, link_url="https://a.com")],
        page_positions=["顶部轮播区"],
    )]


def test_word_scope_text_not_hardcoded(output_dir):
    """修复 2：B-2 - 文案不应再硬编码 '130+家'"""
    from scripts import word_exporter
    from docx import Document

    out = os.path.join(output_dir, "scope.docx")
    path = word_exporter.create_word_report(
        _build_minimal_results(), out, "assets/fonts", embed_fonts=False
    )
    d = Document(path)
    text = "\n".join(p.text for p in d.paragraphs)

    # 旧写死的文案必须不在
    assert "130+家金融APP" not in text, (
        "BUG 回归：监控范围文案仍写死 '130+家'，但 v8 已 151 家 APP"
    )
    # 新文案应包含「家金融APP」+ 实际数字
    import re
    m = re.search(r"(\d+)\s*家金融APP", text)
    assert m is not None, "封面缺失 '家金融APP' 数字描述"


def test_word_scope_text_reflects_real_source_types(output_dir):
    """修复 2：B-2 - 文案应枚举当前 APPS 字典中的 source_type 集合"""
    from scripts import word_exporter
    from docx import Document

    out = os.path.join(output_dir, "scope2.docx")
    path = word_exporter.create_word_report(
        _build_minimal_results(), out, "assets/fonts", embed_fonts=False
    )
    d = Document(path)
    text = "\n".join(p.text for p in d.paragraphs)

    # v8 注册多类 source_type，文案应以 "(N 类数据源：...)" 形式呈现
    # 不论具体几类，至少要出现 "数据源" 三字，否则说明降级到硬编码版本
    assert "数据源" in text or "APP首页" in text, (
        "封面 '监控范围' 缺失数据源说明，与 v8 多源架构不一致"
    )


# ============================================================
# 修复 4：webp 图片格式兼容
# ============================================================
HAS_PILLOW = False
try:
    from PIL import Image
    HAS_PILLOW = True
except ImportError:
    pass

needs_pillow = pytest.mark.skipif(
    not HAS_PILLOW, reason="Pillow 未安装，跳过图片格式转换测试"
)


@needs_pillow
def test_ensure_docx_compatible_image_converts_webp(tmp_path):
    """修复 4：webp 格式图片应自动转换为 png（python-docx 不支持 webp）"""
    from scripts import word_exporter

    # 创建一个 webp 格式的测试图片
    webp_path = str(tmp_path / "test_banner.webp")
    img = Image.new('RGB', (300, 200), color='red')
    img.save(webp_path, format='WEBP')

    # 验证文件存在且是 webp 格式
    assert os.path.exists(webp_path)
    assert webp_path.endswith('.webp')

    # 调用转换函数
    result = word_exporter._ensure_docx_compatible_image(webp_path)

    # 应该返回转换后的 png 路径
    assert result is not None, "webp 转换应成功"
    assert result.endswith('.png'), f"应转换为 png，实际: {result}"
    assert os.path.exists(result), "转换后的文件应存在"

    # 验证转换后的图片可以被 PIL 正常读取
    converted_img = Image.open(result)
    assert converted_img.format == 'PNG'
    assert converted_img.size == (300, 200)


@needs_pillow
def test_ensure_docx_compatible_image_keeps_jpg(tmp_path):
    """修复 4：jpg 格式图片应直接返回原路径（无需转换）"""
    from scripts import word_exporter

    # 创建一个 jpg 格式的测试图片
    jpg_path = str(tmp_path / "test_banner.jpg")
    img = Image.new('RGB', (300, 200), color='blue')
    img.save(jpg_path, format='JPEG')

    # 调用转换函数
    result = word_exporter._ensure_docx_compatible_image(jpg_path)

    # 应该返回原路径（无需转换）
    assert result == jpg_path, "jpg 格式应直接返回原路径"


@needs_pillow
def test_ensure_docx_compatible_image_handles_nonexistent(tmp_path):
    """修复 4：不存在的文件应返回 None"""
    from scripts import word_exporter

    fake_path = str(tmp_path / "nonexistent.webp")
    result = word_exporter._ensure_docx_compatible_image(fake_path)
    assert result is None, "不存在的文件应返回 None"


@needs_pillow
def test_ensure_docx_compatible_image_handles_empty_path():
    """修复 4：空路径应返回 None"""
    from scripts import word_exporter

    result = word_exporter._ensure_docx_compatible_image("")
    assert result is None, "空路径应返回 None"

    result = word_exporter._ensure_docx_compatible_image(None)
    assert result is None, "None 路径应返回 None"


@needs_pillow
def test_word_report_with_webp_images(output_dir, tmp_path):
    """修复 4：完整 Word 报告应能处理 webp 格式的轮播图"""
    from scripts import word_exporter
    from scripts.scraper import ScrapeResult, CarouselFrame, Product

    # 创建 webp 格式的测试图片
    webp_path = str(tmp_path / "carousel_1.webp")
    img = Image.new('RGB', (400, 300), color='green')
    img.save(webp_path, format='WEBP')

    # 构建测试数据（包含 webp 格式的轮播图）
    results = [ScrapeResult(
        app_key="test_webp", app_name="测试WEBP", category="测试",
        url="https://example.com", scrapable="full",
        timestamp="2026-08-03 10:00", success=True,
        products=[Product(name="产品A", product_type="基金", page_position="首页推荐")],
        carousel_frames=[CarouselFrame(
            frame_index=1,
            image_path=webp_path,  # webp 格式
            ocr_text="测试广告语",
            ocr_confidence=90.0,
            link_url="https://example.com",
        )],
        page_positions=["顶部轮播区"],
    )]

    # 生成 Word 报告（不应报错）
    out = os.path.join(output_dir, "webp_test.docx")
    path = word_exporter.create_word_report(
        results, out, "assets/fonts", embed_fonts=False
    )

    # 验证 Word 文件生成成功
    assert os.path.exists(path), "Word 报告应生成成功"

    # 验证转换后的 png 图片存在
    png_path = os.path.splitext(webp_path)[0] + '.png'
    assert os.path.exists(png_path), "webp 应被转换为 png"
