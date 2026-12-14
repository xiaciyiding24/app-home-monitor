#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""commentary_engine.py 单元测试

覆盖：
  1. _classify_text_by_keywords：关键词聚类
  2. _classify_product_by_keywords：产品类型识别
  3. statistical_summary：统计型点评（无 LLM 依赖）
  4. trend_summary：趋势型点评（空 diff 容错）
  5. llm_summary_available：LLM 可用性检测
  6. generate_full_commentary：综合点评入口（默认不调 LLM）
"""
import os
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import unittest
from dataclasses import dataclass, field
from typing import List, Optional

from commentary_engine import (
    _classify_text_by_keywords,
    _classify_product_by_keywords,
    statistical_summary,
    trend_summary,
    llm_summary_available,
    generate_full_commentary,
)


@dataclass
class FakeProduct:
    name: str = ""
    product_type: str = ""


@dataclass
class FakeFrame:
    ocr_text: str = ""
    vision_result: Optional[dict] = None


@dataclass
class FakeResult:
    app_key: str = ""
    app_name: str = ""
    category: str = ""
    products: List = field(default_factory=list)
    carousel_frames: List = field(default_factory=list)
    page_modules: List = field(default_factory=list)
    screenshot_path: str = ""


class TestClassifyText(unittest.TestCase):
    def test_classify_new_user(self):
        """新人理财关键词"""
        self.assertEqual(_classify_text_by_keywords("新人理财首投立享 8%"), "新人理财")

    def test_classify_credit_card(self):
        """信用卡关键词"""
        self.assertEqual(_classify_text_by_keywords("白金卡开卡礼"), "信用卡")

    def test_classify_holiday(self):
        """节日营销"""
        self.assertEqual(_classify_text_by_keywords("春节开门红"), "节日营销")

    def test_classify_none(self):
        """无关键词"""
        self.assertIsNone(_classify_text_by_keywords(""))

    def test_classify_empty_string(self):
        """空字符串安全"""
        self.assertIsNone(_classify_text_by_keywords(""))


class TestClassifyProduct(unittest.TestCase):
    def test_classify_fund(self):
        self.assertEqual(_classify_product_by_keywords("易方达蓝筹精选基金"), "基金")

    def test_classify_insurance(self):
        self.assertEqual(_classify_product_by_keywords("平安福重疾险"), "保险")

    def test_classify_other(self):
        """未命中任何关键词 → 其他"""
        self.assertEqual(_classify_product_by_keywords("随心配套餐"), "其他")


class TestStatisticalSummary(unittest.TestCase):
    def _make_results(self):
        r1 = FakeResult(
            app_key="cmb", app_name="招商银行", category="股份制",
            products=[FakeProduct(name="稳健理财", product_type="理财"),
                      FakeProduct(name="黄金积存", product_type="贵金属")],
            carousel_frames=[FakeFrame(ocr_text="新人理财首投立享 8% 年化"),
                            FakeFrame(ocr_text="信用卡白金卡 开卡礼")],
        )
        r2 = FakeResult(
            app_key="icbc", app_name="工商银行", category="国有大行",
            products=[FakeProduct(name="大额存单 3 年期", product_type="存款")],
            carousel_frames=[FakeFrame(ocr_text="基金定投 智能投顾")],
        )
        return [r1, r2]

    def test_summary_returns_dict(self):
        """返回 dict"""
        result = statistical_summary(self._make_results())
        self.assertIsInstance(result, dict)
        self.assertIn("total_apps", result)
        self.assertIn("highlights", result)

    def test_summary_counts_apps(self):
        """APP 数 = 2"""
        result = statistical_summary(self._make_results())
        self.assertEqual(result["total_apps"], 2)

    def test_summary_counts_products(self):
        """产品数 = 3"""
        result = statistical_summary(self._make_results())
        self.assertEqual(result["total_products"], 3)

    def test_summary_counts_frames(self):
        """轮播帧数 = 3"""
        result = statistical_summary(self._make_results())
        self.assertEqual(result["total_frames"], 3)

    def test_summary_hotsales_distribution(self):
        """推广热点分布"""
        result = statistical_summary(self._make_results())
        hotsales = result["hotsales_distribution"]
        self.assertIn("新人理财", hotsales)
        self.assertIn("信用卡", hotsales)
        self.assertIn("基金定投", hotsales)

    def test_summary_product_types(self):
        """产品类型分布"""
        result = statistical_summary(self._make_results())
        ptypes = result["product_type_distribution"]
        self.assertIn("理财", ptypes)
        self.assertIn("贵金属", ptypes)
        self.assertIn("存款", ptypes)

    def test_summary_category_comparison(self):
        """同类别对比"""
        result = statistical_summary(self._make_results())
        cat_comp = result["category_comparison"]
        self.assertIn("股份制", cat_comp)
        self.assertIn("国有大行", cat_comp)

    def test_summary_highlights_non_empty(self):
        """要点非空"""
        result = statistical_summary(self._make_results())
        self.assertGreater(len(result["highlights"]), 0)

    def test_summary_empty_results(self):
        """空结果容错"""
        result = statistical_summary([])
        self.assertEqual(result["total_apps"], 0)
        self.assertEqual(len(result["highlights"]), 1)
        self.assertIn("未采集", result["highlights"][0])


class TestTrendSummary(unittest.TestCase):
    def test_empty_diffs(self):
        """空 diff 容错"""
        result = trend_summary([])
        self.assertEqual(result["total_changes"], 0)
        self.assertIsNone(result["hottest_app"])
        self.assertIn("首次采集", result["highlights"][0])

    def test_diffs_with_items(self):
        """有 diff 时生成归纳"""
        from dataclasses import dataclass
        @dataclass
        class FakeDiff:
            app_key: str = ""
            app_name: str = ""
            change_type: str = ""
            detail: str = ""

        diffs = [
            FakeDiff(app_key="cmb", app_name="招商银行", change_type="text_changed",
                    detail="文案变了"),
            FakeDiff(app_key="cmb", app_name="招商银行", change_type="frame_added",
                    detail="新增第 3 帧"),
            FakeDiff(app_key="icbc", app_name="工商银行", change_type="product_added",
                    detail="新增产品 A"),
        ]
        result = trend_summary(diffs)
        self.assertEqual(result["total_changes"], 3)
        self.assertEqual(result["hottest_app"], "招商银行")
        self.assertIn("text_changed", result["by_change_type"])


class TestLLMInterface(unittest.TestCase):
    def test_llm_not_available_by_default(self):
        """默认未配 VISION_API_KEY → 不可用"""
        # 先清掉环境变量
        old = os.environ.pop("VISION_API_KEY", None)
        try:
            self.assertFalse(llm_summary_available())
        finally:
            if old:
                os.environ["VISION_API_KEY"] = old

    def test_llm_available_with_env(self):
        """配了 VISION_API_KEY → 可用"""
        os.environ["VISION_API_KEY"] = "test-key"
        try:
            self.assertTrue(llm_summary_available())
        finally:
            del os.environ["VISION_API_KEY"]


class TestGenerateFullCommentary(unittest.TestCase):
    def test_full_commentary_default_no_llm(self):
        """默认不调 LLM"""
        r = FakeResult(app_key="cmb", app_name="招商银行", category="股份制",
                      carousel_frames=[FakeFrame(ocr_text="新人理财")])
        # 确保 LLM 不可用
        old = os.environ.pop("VISION_API_KEY", None)
        try:
            result = generate_full_commentary([r], diffs=None, with_llm=False)
            self.assertIn("statistical", result)
            self.assertIn("trend", result)
            self.assertEqual(result["llm"], {})  # 默认不调 LLM
        finally:
            if old:
                os.environ["VISION_API_KEY"] = old

    def test_full_commentary_with_empty_diffs(self):
        """空 diff 时 trend 不崩"""
        r = FakeResult(app_key="cmb", app_name="招商银行", category="股份制")
        result = generate_full_commentary([r], diffs=[], with_llm=False)
        self.assertEqual(result["trend"]["total_changes"], 0)


if __name__ == "__main__":
    unittest.main()