# -*- coding: utf-8 -*-
"""test_diff_engine.py - 验证 diff 算法 5 种类型"""
import os
import sys
import tempfile
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from storage import RunStorage, FrameRecord, ProductRecord
from diff_engine import diff_runs, diff_recent, summarize_diffs, render_trend_text


@pytest.fixture
def storage():
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db = f.name
    s = RunStorage(db)
    yield s
    s.close()
    try:
        os.unlink(db)
    except Exception:
        pass


def _seed_two_runs(s):
    """seed: base=1帧/1产品；new=1帧改文案+1新帧+1新框架+1新产品"""
    base = s.insert_run("base")
    new = s.insert_run("new")

    s.insert_frame(base, FrameRecord(app_key="tiantian_fund", app_name="天天基金", frame_index=1, ocr_text="新年理财"))
    s.insert_product(base, ProductRecord(app_key="tiantian_fund", app_name="天天基金", name="基金A"))

    s.insert_frame(new, FrameRecord(app_key="tiantian_fund", app_name="天天基金", frame_index=1, ocr_text="春季理财"))
    s.insert_frame(new, FrameRecord(app_key="tiantian_fund", app_name="天天基金", frame_index=2, ocr_text="新品首发"))
    s.insert_product(new, ProductRecord(app_key="tiantian_fund", app_name="天天基金", name="基金A"))
    s.insert_product(new, ProductRecord(app_key="tiantian_fund", app_name="天天基金", name="基金B"))

    return base, new


def test_diff_text_changed(storage):
    base, new = _seed_two_runs(storage)
    diffs = diff_runs(storage, base, new, apps_filter=["tiantian_fund"])
    types = {d.change_type for d in diffs}
    assert "text_changed" in types


def test_diff_frame_added(storage):
    base, new = _seed_two_runs(storage)
    diffs = diff_runs(storage, base, new, apps_filter=["tiantian_fund"])
    frame_adds = [d for d in diffs if d.change_type == "frame_added"]
    assert len(frame_adds) == 1
    assert frame_adds[0].detail.startswith("新增第 2 帧")


def test_diff_product_added(storage):
    base, new = _seed_two_runs(storage)
    diffs = diff_runs(storage, base, new, apps_filter=["tiantian_fund"])
    prod_adds = [d for d in diffs if d.change_type == "product_added"]
    assert len(prod_adds) == 1
    assert "基金B" in prod_adds[0].detail


def test_diff_frame_removed(storage):
    """base 有帧 1,2；new 只有帧 1 → 应有 frame_removed"""
    base = storage.insert_run("base")
    new = storage.insert_run("new")
    storage.insert_frame(base, FrameRecord(app_key="k", app_name="n", frame_index=1, ocr_text="a"))
    storage.insert_frame(base, FrameRecord(app_key="k", app_name="n", frame_index=2, ocr_text="b"))
    storage.insert_frame(new, FrameRecord(app_key="k", app_name="n", frame_index=1, ocr_text="a"))
    diffs = diff_runs(storage, base, new, apps_filter=["k"])
    removed = [d for d in diffs if d.change_type == "frame_removed"]
    assert len(removed) == 1
    assert removed[0].payload["frame_index"] == 2


def test_diff_product_removed(storage):
    base = storage.insert_run("base")
    new = storage.insert_run("new")
    storage.insert_product(base, ProductRecord(app_key="k", app_name="n", name="X"))
    storage.insert_product(base, ProductRecord(app_key="k", app_name="n", name="Y"))
    storage.insert_product(new, ProductRecord(app_key="k", app_name="n", name="X"))
    diffs = diff_runs(storage, base, new, apps_filter=["k"])
    removed = [d for d in diffs if d.change_type == "product_removed"]
    assert len(removed) == 1
    assert "Y" in removed[0].detail


def test_diff_recent_requires_two_runs(storage):
    """只有 1 次 run 时 diff_recent 返回空"""
    storage.insert_run("only-one")
    diffs = diff_recent(storage, "tiantian_fund")
    assert diffs == []


def test_summarize_diffs():
    from diff_engine import DiffItem
    diffs = [
        DiffItem("a", "A", "frame_added", "x"),
        DiffItem("a", "A", "frame_added", "y"),
        DiffItem("a", "A", "text_changed", "z"),
    ]
    s = summarize_diffs(diffs)
    assert s == {"frame_added": 2, "text_changed": 1}


def test_render_trend_text_empty():
    text = render_trend_text([])
    assert "无变化" in text or "无基线" in text
