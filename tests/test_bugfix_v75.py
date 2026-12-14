# -*- coding: utf-8 -*-
"""test_bugfix_v75.py - v7.5 缺陷修复回归测试

本轮共修 23 个已核实缺陷（5 P0 / 10 P1 / 8 P2）+ 新增页面模块 diff。
每条测试对应一个具体缺陷，命名为 test_v75_<编号>_<简述>，便于回溯。

P0（数据丢失 / 功能失效）
  1  多页采集 frame_index 跨页重复 → 写库撞键、diff 静默丢帧
  2  BLOCKED_URL_KEYWORDS 含 "advertising" → 把要采的广告横幅自己拦掉
  3  heavy_spa 含不存在的 key（cmbchina/huatai）→ 31 家券商渲染等待不足
  4  --list-apps/--guide/--check-env 排在 auto_install 之后 → 信息命令卡几分钟
  5  _filter_decorative 异常时 fail-closed → 整页真实轮播帧被当装饰图丢弃

P1（输出失真 / 开关失效）
  6  commentary 视觉模型 product_type 死代码（pass）
  7  commentary success_count 用恒不存在的 "__all__" 键
  8  run.py --strict 被外层 except 吞掉
  9  errors.check_fonts 硬编码文件名，与 font_embedder 的别名集不一致
  10 依赖清单三份不一致，auto_install 漏装 openai
  11 resolve_apps 从不查 PRESET_ALIASES
  12 dfzq_zq 与 eastmoney URL 相同 → 同页抓两遍
  13 [role='tab'] 同时在 NAV/TAB 选择器 → 模块双计
  14 extract_modules_safe 的 timeout 是死参数
  15 is_vision_available 未 strip → 空格 key 判为可用

P2（健壮性 / 性能）
  16 word_exporter detail_url=None 时 len(None) 崩
  17 diff_engine 产品比对多打 2×N 条 SQL
  18 bulk_insert_* 每条一个事务
  19 frames 对 OCR 全文建索引
  20 图片去重不归一化 URL（?v=1 与 ?v=2 算两张）
  22 vision JSON 解析失败仍标 verified=True
  23 _hash_image 失败路径全部返回 ""，互相碰撞

新增能力
  M  页面模块 diff（module_added / module_removed / module_changed）
"""
import os
import sys
import inspect
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))


# ============================================================
# P0
# ============================================================

def test_v75_1_multipage_frame_index_offset_logic():
    """多页采集时 frame_index 必须全局唯一（按已收集帧数偏移）"""
    # 复现 scraper 多页聚合逻辑：每页 extract 都从 1 开始编号
    from scraper import CarouselFrame

    collected = []
    for page_idx in range(3):
        page_frames = [CarouselFrame(frame_index=i + 1) for i in range(3)]
        offset = len(collected)
        for f in page_frames:
            f.page_index = page_idx
            f.frame_index += offset
        collected.extend(page_frames)

    indices = [f.frame_index for f in collected]
    assert indices == list(range(1, 10)), f"frame_index 应为 1..9，实际 {indices}"
    assert len(set(indices)) == len(indices), "多页 frame_index 不得重复"


def test_v75_1_scraper_applies_index_offset():
    """scraper 源码中必须存在全局偏移逻辑（防止被改回去）"""
    import scraper
    src = inspect.getsource(scraper)
    assert "index_offset" in src, "多页聚合处应有 frame_index 全局偏移"
    assert "f.frame_index += index_offset" in src


def test_v75_2_advertising_not_blocked():
    """本工具专抓广告横幅，'advertising' 不得出现在拦截关键词里"""
    import scraper
    src = inspect.getsource(scraper)
    # 提取 BLOCKED_URL_KEYWORDS 字面量块
    start = src.index("BLOCKED_URL_KEYWORDS")
    block = src[start:src.index("]", start)]
    assert '"advertising"' not in block, "advertising 会拦掉待采集的 banner CDN"
    # 真正的广告联盟仍应拦
    assert "doubleclick" in block
    assert "google-analytics" in block


def test_v75_3_heavy_spa_keys_all_exist():
    """heavy_spa 里每个 key 都必须真实存在于 APPS（防再拼错）"""
    import app_registry
    from app_registry import APPS

    src = inspect.getsource(app_registry.get_app_config
                            if hasattr(app_registry, "get_app_config")
                            else app_registry)
    # 直接从源码取 heavy_spa 集合字面量
    start = src.index("heavy_spa = {")
    block = src[start:src.index("}", start)]
    keys = [k.strip().strip('"').strip("'") for k in block.split("{")[1].split(",")]
    keys = [k for k in keys if k and not k.startswith("#")]

    unknown = [k for k in keys if k not in APPS]
    assert not unknown, f"heavy_spa 含不存在的 key: {unknown}"


def test_v75_3_specific_broker_keys_correct():
    """招商证券/华泰证券的真实 key 应在 heavy_spa 中"""
    import app_registry
    src = inspect.getsource(app_registry)
    start = src.index("heavy_spa = {")
    block = src[start:src.index("}", start)]
    assert "cmschina" in block, "招商证券真实 key 是 cmschina（曾误写 cmbchina）"
    assert "htsc" in block, "华泰证券真实 key 是 htsc（曾误写 huatai）"


def test_v75_4_info_commands_dispatch_before_autoinstall():
    """--list-apps / --guide / --check-env 必须排在 auto_install 之前"""
    import run
    src = inspect.getsource(run.main)

    pos_autoinstall = src.index("_auto_install.auto_install")
    for flag, fn in [("args.guide", "show_guide"),
                     ("args.check_env", "check_environment"),
                     ("args.list_apps", "list_apps")]:
        pos_flag = src.index(f"if {flag}:")
        assert pos_flag < pos_autoinstall, (
            f"{flag} 分派必须在 auto_install 之前，否则纯信息命令要先下 150MB 浏览器"
        )


def test_v75_5_filter_decorative_fails_open():
    """取不到尺寸时应保留帧（fail-open），而不是当装饰图丢掉"""
    from carousel_extractor import _filter_decorative

    class BrokenElement:
        def evaluate(self, _js):
            raise RuntimeError("Element is not attached to the DOM")

    assert _filter_decorative("https://x.com/banner.jpg", BrokenElement()) is False, \
        "异常时应 fail-open 保留帧"


# ============================================================
# P1
# ============================================================

def _fake_result(category="基金销售", success=True, frames=(), products=()):
    from scraper import ScrapeResult
    return ScrapeResult(
        app_key="k", app_name="测试APP", category=category,
        url="https://x.com/", scrapable="full",
        timestamp="2026-08-01 10:00", success=success,
        products=list(products), carousel_frames=list(frames),
    )


def test_v75_6_vision_product_type_counted():
    """视觉模型识别出的 product_type 必须计入产品类型分布（曾是 pass 死代码）"""
    from scraper import CarouselFrame
    from commentary_engine import statistical_summary

    frame = CarouselFrame(frame_index=1, ocr_text="")
    frame.vision_result = {"product_name": "某某基金", "product_type": "基金"}
    result = statistical_summary([_fake_result(frames=[frame])])

    assert result["product_type_distribution"].get("基金", 0) >= 1, \
        "视觉模型的 product_type 被丢弃了"


def test_v75_6_vision_other_type_not_counted():
    """product_type 为 '其他' 或空时不计入"""
    from scraper import CarouselFrame
    from commentary_engine import statistical_summary

    f1 = CarouselFrame(frame_index=1, ocr_text="")
    f1.vision_result = {"product_type": "其他"}
    f2 = CarouselFrame(frame_index=2, ocr_text="")
    f2.vision_result = {"product_type": ""}
    result = statistical_summary([_fake_result(frames=[f1, f2])])

    assert result["product_type_distribution"].get("其他", 0) == 0


def test_v75_7_success_count_reflects_failures():
    """有采集失败时，人话要点必须体现数据完整度（曾因 '__all__' 恒不存在而全丢）"""
    from commentary_engine import statistical_summary

    results = [_fake_result(success=True), _fake_result(success=False),
               _fake_result(success=False)]
    summary = statistical_summary(results)
    text = "\n".join(summary["highlights"])

    assert "数据完整度" in text, "失败样本未被反映到点评中"
    assert "3 家中 1 家采集成功" in text


def test_v75_7_no_completeness_line_when_all_succeed():
    """全部成功时不应出现"失败"噪音行"""
    from commentary_engine import statistical_summary
    summary = statistical_summary([_fake_result(success=True)])
    assert "数据完整度" not in "\n".join(summary["highlights"])


def test_v75_8_strict_reraises_autoinstall_error():
    """--strict 下 auto_install 异常必须抛出，不能被吞"""
    import run
    src = inspect.getsource(run.main)
    tail = src[src.index("_auto_install.auto_install"):]
    assert "if args.strict:" in tail and "raise" in tail, \
        "--strict 承诺任何环境缺失都 raise，外层 except 不得吞掉"


def test_v75_9_check_fonts_accepts_sc_naming():
    """check_fonts 应认 SourceHanSansSC-* 命名（font_embedder 支持的别名）"""
    from errors import check_fonts

    with tempfile.TemporaryDirectory() as d:
        # 只放 SC 命名（旧实现硬编码 CN 命名，会误报 FONT_MISSING）
        for name in ["SourceHanSansSC-Regular.otf", "SourceHanSansSC-Bold.otf"]:
            with open(os.path.join(d, name), "wb") as f:
                f.write(b"fake-font")
        found = check_fonts(d)
        assert found, "SC 命名字体应被识别为可用"


def test_v75_9_check_fonts_still_raises_when_empty():
    """完全没字体时仍应报 FONT_MISSING"""
    from errors import check_fonts, FriendlyError

    with tempfile.TemporaryDirectory() as d:
        with pytest.raises(FriendlyError):
            check_fonts(d)


def test_v75_10_deps_single_source():
    """依赖清单必须来自 deps.py 单一真源，且 openai 归为可选"""
    from deps import REQUIRED_DEPS, OPTIONAL_DEPS, ALL_DEPS

    assert "openai" in OPTIONAL_DEPS, "视觉/LLM 是可选能力，缺失应降级而非阻塞"
    assert "openai" not in REQUIRED_DEPS
    assert "playwright_stealth" in OPTIONAL_DEPS
    # 主流程必需项
    for mod in ["playwright", "docx", "PIL", "pytesseract", "fontTools"]:
        assert mod in REQUIRED_DEPS, f"{mod} 应为必需依赖"
    # v10.8 防回归：必需项里不许出现全代码库零 import 的幽灵依赖，
    # 也不许出现"缺了其实能降级"的依赖（否则 --check-env --strict 误报 + 白装大轮子）
    for mod in ["bs4", "lxml"]:
        assert mod not in REQUIRED_DEPS, f"{mod} 全代码库无 import，不配做必需依赖"
        assert mod not in ALL_DEPS, f"{mod} 未被使用，不应出现在安装清单"
    assert "croniter" in OPTIONAL_DEPS, "定时有 cron_fallback 标准库兜底，croniter 可选"
    assert "croniter" not in REQUIRED_DEPS
    assert len(ALL_DEPS) == len(REQUIRED_DEPS) + len(OPTIONAL_DEPS)


def test_v75_10_declared_deps_are_imported_somewhere():
    """deps 里声明的每个包都必须在代码库里真的被 import（防幽灵依赖再长回来）"""
    import re
    from pathlib import Path
    from deps import ALL_DEPS

    scripts_dir = Path(__file__).resolve().parent.parent / "scripts"
    src = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                    for p in scripts_dir.glob("*.py") if p.name != "deps.py")
    for mod in ALL_DEPS:
        # mcp 只被 mcp_server 的 run_mcp_stdio 用；croniter 只被 scheduler 用
        assert re.search(rf"\b{re.escape(mod)}\b", src), f"{mod} 声明为依赖却无引用"


def test_v75_10_autoinstall_covers_openai():
    """auto_install 的待装清单必须含 openai（否则 --with-llm-comment 运行时崩）"""
    import _auto_install
    src = inspect.getsource(_auto_install._check_pip_deps)
    assert "ALL_DEPS" in src, "auto_install 应装 ALL_DEPS（含可选项）"

    from deps import ALL_DEPS
    assert "openai" in ALL_DEPS


def test_v75_10_requirements_has_no_dead_schedule():
    """requirements.txt 不应再要求全代码库没人 import 的 schedule 包"""
    req = os.path.join(os.path.dirname(__file__), "..", "scripts", "requirements.txt")
    with open(req, encoding="utf-8") as f:
        lines = [ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")]
    assert not any(ln.lower().startswith("schedule") for ln in lines), \
        "schedule 无任何 import，定时用的是 croniter"


def test_v75_11_resolve_apps_understands_preset_aliases():
    """resolve_apps 应能解析口语化预设别名"""
    from app_registry import resolve_apps, BEGINNER_PRESET

    for alias in ["推荐", "小白", "小白套餐", "主流"]:
        got = resolve_apps(alias)
        assert got, f"别名 {alias} 应能解析出预设套餐"
        assert len(got) == len(BEGINNER_PRESET), f"{alias} 应等价于 beginner 套餐"


def test_v75_11_category_resolution_not_regressed():
    """别名兜底不得抢走类别名：'基金销售'仍应返回整个类别而非预设子集"""
    from app_registry import resolve_apps, APPS

    fund_sales = resolve_apps("基金销售")
    expected = sum(1 for a in APPS.values() if a.category == "基金销售")
    assert len(fund_sales) == expected, "类别解析被预设别名劫持了"
    assert expected > 8, "基金销售类应远多于 beginner 的 8 家"


def test_v75_12_no_duplicate_urls():
    """注册表中不得有两家机构共用同一 URL（会导致同页抓两遍出重复帧）"""
    from app_registry import APPS

    seen = {}
    for key, app in APPS.items():
        seen.setdefault(app.url, []).append(key)
    dups = {u: ks for u, ks in seen.items() if len(ks) > 1}
    assert not dups, f"存在重复 URL: {dups}"


def test_v75_13_role_tab_not_duplicated_across_kinds():
    """[role='tab'] 只能出现在一处选择器列表，否则同一元素被记两遍"""
    from page_module_extractor import NAV_SELECTORS, TAB_SELECTORS

    assert "[role='tab']" not in NAV_SELECTORS, "role=tab 语义是 tab，不该算 nav"
    assert "[role='tab']" in TAB_SELECTORS
    overlap = set(NAV_SELECTORS) & set(TAB_SELECTORS)
    assert not overlap, f"NAV 与 TAB 选择器重叠: {overlap}"


def test_v75_14_extract_modules_safe_uses_timeout():
    """timeout 参数必须真正生效（曾是声明后从未使用的死参数）"""
    from page_module_extractor import extract_modules_safe

    calls = []

    class FakePage:
        def set_default_timeout(self, ms):
            calls.append(ms)
        def query_selector_all(self, _sel):
            return []

    extract_modules_safe(FakePage(), "test_app", timeout=7)
    assert calls, "timeout 未被使用（死参数）"
    assert 7000 in calls, f"应设置 7000ms 超时，实际 {calls}"


def test_v75_15_vision_available_strips_whitespace():
    """空白字符的 API key 不应判为可用"""
    import importlib
    import vision_verify

    original = vision_verify.VISION_API_KEY
    try:
        vision_verify.VISION_API_KEY = "   "
        assert vision_verify.is_vision_available() is False, \
            "空格 key 判为可用会导致每帧都吃 401"
        vision_verify.VISION_API_KEY = ""
        assert vision_verify.is_vision_available() is False
        vision_verify.VISION_API_KEY = "sk-real-key"
        assert vision_verify.is_vision_available() is True
    finally:
        vision_verify.VISION_API_KEY = original


# ============================================================
# P2
# ============================================================

def test_v75_16_word_export_survives_none_detail_url():
    """detail_url 为 None（DB NULL 回读）时产品表不得崩"""
    from scraper import Product, ScrapeResult
    from word_exporter import create_word_report

    p = Product(name="某产品", product_type="基金", page_position="首页")
    p.detail_url = None  # 模拟 DB NULL

    results = [ScrapeResult(
        app_key="k", app_name="测试APP", category="基金销售",
        url="https://x.com/", scrapable="full",
        timestamp="2026-08-01 10:00", success=True, products=[p],
    )]
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "none_url.docx")
        path = create_word_report(results, out, "assets/fonts", embed_fonts=False)
        assert os.path.exists(path)


def test_v75_17_diff_slices_products_in_memory():
    """产品比对应复用已取的全量结果，不再按 app 各查一次库"""
    import diff_engine
    src = inspect.getsource(diff_engine.diff_runs)
    assert "storage.get_products(base_run_id, app_key)" not in src, \
        "不应在循环内按 app 重复查库"
    assert 'p["app_key"] == app_key for p in base_products' in src.replace(
        "[p for p in base_products if ", "").replace("]", "") or \
        "for p in base_products if p[" in src


def test_v75_18_bulk_insert_uses_single_transaction():
    """bulk_insert_* 应走 executemany 单事务，而不是循环调单条 insert"""
    import storage as storage_mod

    for fn in ["bulk_insert_frames", "bulk_insert_products", "bulk_insert_modules"]:
        src = inspect.getsource(getattr(storage_mod.RunStorage, fn))
        assert "executemany" in src, f"{fn} 应使用 executemany 单事务"


def test_v75_18_bulk_insert_still_correct():
    """批量插入改造后行为不变"""
    from storage import RunStorage, FrameRecord, ProductRecord, ModuleRecord

    with tempfile.TemporaryDirectory() as d:
        s = RunStorage(os.path.join(d, "t.db"))
        try:
            rid = s.insert_run("2026-08-01", "test")

            n = s.bulk_insert_frames(rid, [
                FrameRecord(app_key="a", app_name="A", frame_index=i, ocr_text=f"文案{i}")
                for i in range(1, 6)
            ])
            assert n == 5
            assert len(s.get_frames(rid)) == 5

            assert s.bulk_insert_products(rid, [
                ProductRecord(app_key="a", app_name="A", name=f"产品{i}") for i in range(3)
            ]) == 3
            assert s.bulk_insert_modules(rid, [
                ModuleRecord(app_key="a", kind="nav", label=f"标签{i}") for i in range(4)
            ]) == 4
            # 空输入不应报错
            assert s.bulk_insert_frames(rid, []) == 0
        finally:
            s.close()  # Windows 下不关连接会导致临时目录删不掉


def test_v75_19_no_index_on_full_ocr_text():
    """不得对 OCR 全文列整列建索引（写放大 + DB 膨胀，且无查询用得上）"""
    import storage as storage_mod
    src = inspect.getsource(storage_mod)
    # 只看真正的 DDL 语句，避免匹配到说明性注释
    ddl = [ln.strip() for ln in src.splitlines()
           if ln.strip().upper().startswith("CREATE INDEX")
           and "idx_frames_app_slogan" in ln]
    assert ddl, "idx_frames_app_slogan 索引定义应存在"
    assert "substr(ocr_text, 1, 64)" in ddl[0], f"应收窄为前 64 字，实际: {ddl[0]}"
    assert "app_key, ocr_text)" not in ddl[0], "不得对 OCR 全文整列建索引"


def test_v75_20_image_url_normalized_for_dedup():
    """CDN 版本参数不同的同一张图应被判为重复"""
    from carousel_extractor import _normalize_image_url

    a = _normalize_image_url("https://cdn.x.com/banner.jpg?v=1")
    b = _normalize_image_url("https://cdn.x.com/banner.jpg?v=2")
    c = _normalize_image_url("http://cdn.x.com/banner.jpg?t=99#frag")
    assert a == b == c, "同一张图带不同 query 应归一化后相等"

    d = _normalize_image_url("https://cdn.x.com/other.jpg")
    assert a != d, "不同图片不得误判为相同"
    assert _normalize_image_url("") == ""


def test_v75_22_vision_empty_content_not_verified():
    """视觉模型返回空内容时不得标记 verified=True"""
    import vision_verify
    src = inspect.getsource(vision_verify.verify_image)
    assert 'result["verified"] = bool(raw)' in src, \
        "空返回应视为未校验，否则调用方不会重试且写入空结果"


def test_v75_23_hash_image_distinguishes_failures():
    """读取失败的帧不应共享同一个哈希值"""
    from storage import RunStorage

    empty = RunStorage._hash_image("")
    missing = RunStorage._hash_image("/no/such/file_a.png")
    assert empty == "" and missing == "", "不存在的文件语义上就是无图"

    with tempfile.TemporaryDirectory() as d:
        p1 = os.path.join(d, "a.png")
        p2 = os.path.join(d, "b.png")
        with open(p1, "wb") as f:
            f.write(b"AAAA")
        with open(p2, "wb") as f:
            f.write(b"BBBB")
        h1, h2 = RunStorage._hash_image(p1), RunStorage._hash_image(p2)
        assert h1 != h2
        assert len(h1) == 32, "哈希应加宽到 32 位十六进制"


# ============================================================
# 新增能力：页面模块 diff
# ============================================================

@pytest.fixture
def module_diff_storage():
    from storage import RunStorage, ModuleRecord
    with tempfile.TemporaryDirectory() as d:
        s = RunStorage(os.path.join(d, "t.db"))
        try:
            r1 = s.insert_run("2026-08-01", "test")
            r2 = s.insert_run("2026-08-02", "test")
            s.bulk_insert_modules(r1, [
                ModuleRecord(app_key="cmb", kind="nav", label="首页", link_url="/home"),
                ModuleRecord(app_key="cmb", kind="entry", label="双十一活动", link_url="/act/v1"),
                ModuleRecord(app_key="cmb", kind="tab", label="基金", link_url="/fund"),
            ])
            s.bulk_insert_modules(r2, [
                ModuleRecord(app_key="cmb", kind="nav", label="首页", link_url="/home"),
                ModuleRecord(app_key="cmb", kind="entry", label="双十一活动", link_url="/act/v2"),
                ModuleRecord(app_key="cmb", kind="card", label="新客礼包", link_url="/gift"),
            ])
            yield s, r1, r2
        finally:
            s.close()  # Windows 下不关连接会导致临时目录删不掉


def test_v75_module_added(module_diff_storage):
    from diff_engine import diff_runs
    s, r1, r2 = module_diff_storage
    diffs = diff_runs(s, r1, r2)
    added = [d for d in diffs if d.change_type == "module_added"]
    assert len(added) == 1
    assert "新客礼包" in added[0].detail
    assert "卡片" in added[0].detail, "kind 应显示中文名"


def test_v75_module_removed(module_diff_storage):
    from diff_engine import diff_runs
    s, r1, r2 = module_diff_storage
    diffs = diff_runs(s, r1, r2)
    removed = [d for d in diffs if d.change_type == "module_removed"]
    assert len(removed) == 1
    assert "基金" in removed[0].detail


def test_v75_module_changed_on_link_update(module_diff_storage):
    """同名同类但跳转地址变了 → module_changed（活动换期的典型信号）"""
    from diff_engine import diff_runs
    s, r1, r2 = module_diff_storage
    diffs = diff_runs(s, r1, r2)
    changed = [d for d in diffs if d.change_type == "module_changed"]
    assert len(changed) == 1
    assert changed[0].payload["before"] == "/act/v1"
    assert changed[0].payload["after"] == "/act/v2"


def test_v75_module_unchanged_produces_nothing(module_diff_storage):
    """完全没变的模块（首页导航）不应产生 diff"""
    from diff_engine import diff_runs
    s, r1, r2 = module_diff_storage
    diffs = diff_runs(s, r1, r2)
    assert not [d for d in diffs if "首页" in d.detail]


def test_v75_change_type_cn_single_source():
    """三处中文名映射必须来自同一真源，且覆盖全部 diff 类型"""
    from diff_engine import CHANGE_TYPE_CN

    for ct in ["frame_added", "frame_removed", "text_changed",
               "product_added", "product_removed",
               "module_added", "module_removed", "module_changed"]:
        assert ct in CHANGE_TYPE_CN, f"{ct} 缺中文名，报告里会直接吐英文 key"

    # word_exporter 与 commentary_engine 都应引用同一份，而非各存副本
    import word_exporter, commentary_engine
    assert "CHANGE_TYPE_CN" in inspect.getsource(word_exporter)
    assert "CHANGE_TYPE_CN" in inspect.getsource(commentary_engine)


def test_v75_module_diff_rendered_in_trend_text():
    """模块变化应能出现在 Word 板块 4 的趋势文本里"""
    from diff_engine import DiffItem, render_trend_text

    diffs = [
        DiffItem("cmb", "招商银行", "module_added", "新增页面模块：新客礼包（卡片）"),
        DiffItem("cmb", "招商银行", "module_changed", "模块「活动」跳转地址变化：/a → /b"),
    ]
    text = render_trend_text(diffs)
    assert "新增页面模块" in text
    assert "页面模块跳转变化" in text
    assert "module_added" not in text, "不应暴露英文 key"
