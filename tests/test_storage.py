# -*- coding: utf-8 -*-
"""test_storage.py - 验证 sqlite 存储 CRUD + 索引 + 事务"""
import os
import sys
import tempfile
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from storage import (
    RunStorage, RunRecord, FrameRecord, ProductRecord, ModuleRecord,
    save_results_to_storage,
)


@pytest.fixture
def storage():
    """每个测试用独立 db"""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db = f.name
    s = RunStorage(db)
    yield s
    s.close()
    try:
        os.unlink(db)
    except Exception:
        pass


def test_init_creates_tables(storage):
    """schema 应创建 5 张表"""
    conn = storage._get_conn()
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()]
    assert "runs" in tables
    assert "frames" in tables
    assert "products" in tables
    assert "page_modules" in tables
    assert "diffs" in tables


def test_insert_and_list_runs(storage):
    """插入 run + 列出"""
    rid = storage.insert_run("test-spec", word_path="/tmp/x.docx",
                              success_count=2, failure_count=1, duration_sec=10.0)
    runs = storage.list_runs()
    assert len(runs) == 1
    assert runs[0].id == rid
    assert runs[0].apps_spec == "test-spec"
    assert runs[0].success_count == 2
    assert runs[0].failure_count == 1


def test_insert_frame_with_image_hash(storage):
    """frame 应有 image_hash"""
    rid = storage.insert_run("t")
    # 写个临时图片测 hash
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as img:
        img.write(b"fake-image-bytes")
        img_path = img.name
    try:
        fid = storage.insert_frame(rid, FrameRecord(
            app_key="tiantian_fund", app_name="天天基金", frame_index=1,
            image_path=img_path, ocr_text="新年理财", ocr_confidence=85.0,
            link_url="https://example.com",
        ))
        frames = storage.get_frames(rid, "tiantian_fund")
        assert len(frames) == 1
        assert frames[0]["ocr_text"] == "新年理财"
        assert frames[0]["image_hash"] != ""
        # v7.5-23：哈希从 16 位加宽到 32 位十六进制，降低碰撞概率
        assert len(frames[0]["image_hash"]) == 32
    finally:
        os.unlink(img_path)


def test_insert_product(storage):
    rid = storage.insert_run("t")
    pid = storage.insert_product(rid, ProductRecord(
        app_key="tiantian_fund", app_name="天天基金",
        name="基金A", type="基金", page_position="首页推荐",
    ))
    products = storage.get_products(rid, "tiantian_fund")
    assert len(products) == 1
    assert products[0]["name"] == "基金A"
    assert products[0]["type"] == "基金"


def test_insert_module(storage):
    rid = storage.insert_run("t")
    mid = storage.insert_module(rid, ModuleRecord(
        app_key="tiantian_fund", kind="nav", label="首页", link_url="https://example.com"
    ))
    modules = storage.get_modules(rid, "tiantian_fund")
    assert len(modules) == 1
    assert modules[0]["kind"] == "nav"


def test_bulk_insert(storage):
    rid = storage.insert_run("t")
    frames = [FrameRecord(app_key="k", app_name="n", frame_index=i,
                          image_path="", ocr_text=f"frame{i}") for i in range(1, 4)]
    n = storage.bulk_insert_frames(rid, frames)
    assert n == 3
    assert storage.count_frames(rid) == 3


def test_get_latest_run(storage):
    rid1 = storage.insert_run("first")
    rid2 = storage.insert_run("second")
    latest = storage.get_latest_run()
    assert latest.id == rid2


def test_save_results_to_storage():
    """save_results_to_storage 包装器应正确转换 ScrapeResult"""
    from dataclasses import dataclass, field
    from typing import List

    @dataclass
    class MockProduct:
        name: str = ""
        product_type: str = ""
        page_position: str = ""
        detail_url: str = ""

    @dataclass
    class MockFrame:
        frame_index: int = 0
        image_path: str = ""
        image_url: str = ""
        ocr_text: str = ""
        ocr_confidence: float = 0.0
        link_url: str = ""
        page_position: str = ""
        vision_result: dict = None

    @dataclass
    class MockResult:
        app_key: str = ""
        app_name: str = ""
        products: List[MockProduct] = field(default_factory=list)
        carousel_frames: List[MockFrame] = field(default_factory=list)

    r = MockResult(
        app_key="tiantian_fund", app_name="天天基金",
        products=[MockProduct(name="基金A", product_type="基金")],
        carousel_frames=[MockFrame(frame_index=1, ocr_text="新年", vision_result={"ad_slogan": "新年快乐"})],
    )

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db = f.name
    try:
        s = RunStorage(db)
        rid = s.insert_run("t")
        result = save_results_to_storage(s, rid, [r])
        assert result["frames"] == 1
        assert result["products"] == 1
        frames = s.get_frames(rid, "tiantian_fund")
        assert frames[0]["vision_slogan"] == "新年快乐"
        s.close()
    finally:
        os.unlink(db)
