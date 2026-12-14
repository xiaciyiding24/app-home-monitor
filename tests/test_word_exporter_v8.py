# -*- coding: utf-8 -*-
"""
test_word_exporter_v8.py - v8 Word 报告新板块测试（真实生成 docx）

覆盖：板块六~十空安全渲染、新闻/舆论/文字广告/跨源表格、混合数据源。
"""

import sys
import os
import tempfile
import unittest
from dataclasses import dataclass, field
from typing import List

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from word_exporter import create_word_report
from commentary_engine import generate_full_commentary


@dataclass
class FakeNews:
    title: str = ""
    url: str = ""
    publish_time: str = ""
    summary: str = ""
    author: str = ""
    source_name: str = ""
    content_hash: str = ""
    sentiment: str = ""
    tags: str = ""


@dataclass
class FakePost:
    title: str = ""
    content: str = ""
    author: str = ""
    publish_time: str = ""
    reply_count: int = 0
    like_count: int = 0
    view_count: int = 0
    content_hash: str = ""
    sentiment: str = ""


@dataclass
class FakeTextAd:
    ad_text: str = ""
    link_url: str = ""
    page_position: str = ""
    content_hash: str = ""


@dataclass
class FakeVideo:
    title: str = ""
    video_url: str = ""
    video_path: str = ""
    poster_path: str = ""
    frame_paths: List = field(default_factory=list)
    transcript: str = ""
    ocr_combined: str = ""
    duration_sec: float = 0.0
    publish_time: str = ""
    content_hash: str = ""


@dataclass
class FakeFrame:
    frame_index: int = 0
    image_path: str = ""
    image_url: str = ""
    ocr_text: str = ""
    ocr_confidence: float = 0.0
    needs_vision_verify: bool = False
    vision_result: dict = None
    page_position: str = ""
    link_url: str = ""
    page_index: int = 0
    page_url: str = ""


@dataclass
class FakeProduct:
    name: str = ""
    product_type: str = ""
    yield_rate: str = ""
    risk_level: str = ""
    page_position: str = ""
    detail_url: str = ""


@dataclass
class FakeResult:
    app_key: str = ""
    app_name: str = ""
    category: str = ""
    url: str = ""
    scrapable: str = "full"
    timestamp: str = ""
    screenshot_path: str = ""
    products: List = field(default_factory=list)
    carousel_frames: List = field(default_factory=list)
    page_positions: List = field(default_factory=list)
    page_modules: List = field(default_factory=list)
    pages: List = field(default_factory=list)
    notes: str = ""
    error: str = None
    success: bool = True
    source_type: str = "app"
    news: List = field(default_factory=list)
    posts: List = field(default_factory=list)
    text_ads: List = field(default_factory=list)
    videos: List = field(default_factory=list)


def _gen_report(results, commentary=None):
    fd, path = tempfile.mkstemp(suffix=".docx")
    os.close(fd)
    try:
        from docx import Document
        if commentary is None:
            commentary = generate_full_commentary(results)
        create_word_report(results, path, "", embed_fonts=False, with_trend=True,
                           commentary=commentary)
        doc = Document(path)
        texts = [p.text for p in doc.paragraphs if p.text.strip()]
        # 表格内容也要收集（新闻/广告多在表格里）
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text.strip():
                        texts.append(cell.text)
        return path, texts
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


class TestWordExporterV8(unittest.TestCase):
    def test_all_sections_empty_safe(self):
        """空数据时新板块应渲染占位而非崩溃"""
        r = FakeResult(app_key="x", app_name="空", category="财经媒体")
        path, texts = _gen_report([r])
        joined = " ".join(texts)
        self.assertIn("媒体新闻监测", joined)
        self.assertIn("舆论监控", joined)
        self.assertIn("文字广告汇总", joined)
        self.assertIn("视频广告监控", joined)
        self.assertIn("跨源横向对比", joined)

    def test_news_section_renders_items(self):
        r = FakeResult(app_key="csb", app_name="中国证券报", category="财经媒体",
                       source_type="media",
                       news=[FakeNews(title="招行发布新理财", source_name="中国证券报")])
        path, texts = _gen_report([r])
        self.assertTrue(any("招行发布新理财" in t for t in texts))

    def test_opinion_section_renders_hot_posts(self):
        r = FakeResult(app_key="guba", app_name="东方财富股吧", category="财经论坛",
                       source_type="forum",
                       posts=[FakePost(title="某基金回撤", reply_count=500, view_count=5000)])
        path, texts = _gen_report([r])
        self.assertTrue(any("某基金回撤" in t for t in texts))

    def test_text_ad_section_renders(self):
        r = FakeResult(app_key="cmb_web", app_name="招商银行官网", category="官网深爬",
                       source_type="website",
                       text_ads=[FakeTextAd(ad_text="限时理财7天")])
        path, texts = _gen_report([r])
        self.assertTrue(any("限时理财7天" in t for t in texts))

    def test_video_section_renders(self):
        r = FakeResult(app_key="bili", app_name="B站基金区", category="自媒体",
                       source_type="social",
                       videos=[FakeVideo(title="宣传片", transcript="欢迎选购",
                                         duration_sec=60.0)])
        path, texts = _gen_report([r])
        self.assertTrue(any("宣传片" in t for t in texts))
        self.assertTrue(any("欢迎选购" in t for t in texts))

    def test_cross_source_matrix(self):
        r1 = FakeResult(app_key="cmb_web", app_name="招商银行官网", category="官网深爬",
                        source_type="website",
                        carousel_frames=[FakeFrame(frame_index=1, ocr_text="新人理财")])
        r2 = FakeResult(app_key="guba", app_name="东方财富股吧", category="财经论坛",
                        source_type="forum",
                        posts=[FakePost(title="贴A", reply_count=10, view_count=100)])
        path, texts = _gen_report([r1, r2])
        joined = " ".join(texts)
        self.assertIn("招商银行官网", joined)
        self.assertIn("广告投放量", joined)

    def test_mixed_sources_no_crash(self):
        r1 = FakeResult(app_key="cmb_web", app_name="招行官网", category="官网深爬",
                        source_type="website",
                        news=[FakeNews(title="招行新闻", source_name="招行官网")],
                        text_ads=[FakeTextAd(ad_text="广告")])
        r2 = FakeResult(app_key="csb", app_name="中国证券报", category="财经媒体",
                        source_type="media",
                        news=[FakeNews(title="证券报新闻", source_name="中国证券报")])
        r3 = FakeResult(app_key="bili", app_name="B站", category="自媒体",
                        source_type="social",
                        videos=[FakeVideo(title="视频", transcript="字幕内容")])
        path, texts = _gen_report([r1, r2, r3])
        joined = " ".join(texts)
        self.assertIn("招行官网", joined)
        self.assertIn("中国证券报", joined)
        self.assertIn("B站", joined)


if __name__ == "__main__":
    unittest.main()
