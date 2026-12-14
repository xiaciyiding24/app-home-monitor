#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scraper.py 与 ocr_extractor.py 的纯逻辑单元测试（无 Playwright 依赖）

覆盖：
  1. detect_product_type 关键词识别（不依赖网络）
  2. Product 数据结构默认值
  3. CarouselFrame 数据结构默认值
  4. extract_text_from_image 的错误降级（文件不存在）
  5. APP_SCANT 处理不同 scrapable 值（none/full/partial）的入口分流
"""
import sys
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import unittest

from scraper import (
    detect_product_type, Product, CarouselFrame, ScrapeResult,
    PRODUCT_TYPE_KEYWORDS,
    AppScraper,
)
from ocr_extractor import extract_text_from_image


class TestDetectProductType(unittest.TestCase):
    """产品类型启发式识别"""

    def test_detect_fund(self):
        self.assertEqual(detect_product_type("易方达蓝筹精选混合"), "基金")
        self.assertEqual(detect_product_type("沪深300指数ETF联接"), "基金")
        self.assertEqual(detect_product_type("基金定投组合"), "基金")

    def test_detect_insurance(self):
        self.assertEqual(detect_product_type("国寿福年金保险"), "保险")
        self.assertEqual(detect_product_type("重疾险保障计划"), "保险")

    def test_detect_wealth(self):
        self.assertEqual(detect_product_type("稳享添利理财"), "理财")
        self.assertEqual(detect_product_type("专属财富计划"), "理财")

    def test_detect_loan(self):
        self.assertEqual(detect_product_type("e贷信用贷"), "贷款")
        self.assertEqual(detect_product_type("房抵贷消费贷"), "贷款")

    def test_detect_credit_card(self):
        self.assertEqual(detect_product_type("白金信用卡"), "信用卡")
        self.assertEqual(detect_product_type("百夫长钻石卡"), "信用卡")

    def test_detect_precious_metal(self):
        self.assertEqual(detect_product_type("熊猫金币积存"), "贵金属")
        self.assertEqual(detect_product_type("账户外汇"), "贵金属")

    def test_detect_deposit(self):
        self.assertEqual(detect_product_type("大额存单"), "存款")
        self.assertEqual(detect_product_type("结构性存款"), "存款")

    def test_detect_unknown_returns_other(self):
        self.assertEqual(detect_product_type("完全不相关产品"), "其他")
        self.assertEqual(detect_product_type(""), "其他")


class TestGuessPosition(unittest.TestCase):
    """页面位置启发式识别（通过 AppScraper 实例方法）"""

    def setUp(self):
        self.scraper = AppScraper()

    def test_banner_position(self):
        # _guess_position 是 instance method
        self.assertIn("轮播", self.scraper._guess_position(".banner img"))
        self.assertIn("轮播", self.scraper._guess_position(".swiper img"))
        self.assertIn("轮播", self.scraper._guess_position(".carousel img"))

    def test_hot_position(self):
        self.assertIn("热门", self.scraper._guess_position(".hot-product a"))
        self.assertIn("热门", self.scraper._guess_position(".recommend-item"))

    def test_list_position(self):
        self.assertIn("列表", self.scraper._guess_position(".product-list li"))
        self.assertIn("列表", self.scraper._guess_position(".item-card"))

    def test_default_position(self):
        self.assertEqual(self.scraper._guess_position(".unknown"), "首页推荐位")


class TestDataStructures(unittest.TestCase):
    """ScrapeResult 等数据结构默认值"""

    def test_product_defaults(self):
        p = Product(name="x")
        self.assertEqual(p.name, "x")
        self.assertEqual(p.product_type, "")
        self.assertEqual(p.yield_rate, "")
        self.assertEqual(p.risk_level, "")
        self.assertEqual(p.page_position, "")
        self.assertEqual(p.detail_url, "")

    def test_carousel_frame_defaults(self):
        f = CarouselFrame()
        self.assertEqual(f.frame_index, 0)
        self.assertEqual(f.image_path, "")
        self.assertEqual(f.ocr_text, "")
        self.assertEqual(f.ocr_confidence, 0.0)
        # 默认 needs_vision_verify 应该是 True（保守起见）
        self.assertTrue(f.needs_vision_verify)
        self.assertIsNone(f.vision_result)

    def test_scrape_result_defaults(self):
        r = ScrapeResult(app_key="x", app_name="y")
        self.assertEqual(r.app_key, "x")
        self.assertEqual(r.app_name, "y")
        self.assertFalse(r.success)  # 重要：默认失败，需明确置 True
        self.assertIsNone(r.error)
        self.assertEqual(r.products, [])
        self.assertEqual(r.carousel_frames, [])


class TestScraperNotScrapable(unittest.TestCase):
    """v7.2 BUG 修复：scrapable=none 的 APP 不调用浏览器，直接返回降级结果"""

    def test_scrapable_none_returns_immediately(self):
        """不可爬的 APP 不应启动 Playwright（节省时间）"""
        from app_registry import APPS
        ant = APPS["ant_fortune"]
        self.assertEqual(ant.scrapable, "none")

        scraper = AppScraper(headless=True)
        result = scraper.scrape(ant, "/tmp/data")

        # 应立即返回（result.success=False, error 非空）
        self.assertFalse(result.success)
        self.assertIn("无公开Web首页", result.error or "")
        self.assertEqual(len(result.products), 0)
        self.assertEqual(len(result.carousel_frames), 0)


class TestOcrExtractorErrorHandling(unittest.TestCase):
    """OCR 错误处理降级"""

    def test_nonexistent_file_returns_error(self):
        """不存在的图片路径应返回 error 字段，不抛异常"""
        result = extract_text_from_image("/tmp/definitely_not_a_real_image_xxx.png")
        self.assertIn("error", result)
        self.assertIsNotNone(result["error"])
        self.assertIsInstance(result["error"], str)
        # 必须包含"图片文件不存在"说明
        self.assertIn("图片文件不存在", result["error"])
        # OCR 文本应为空
        self.assertEqual(result.get("text", ""), "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
