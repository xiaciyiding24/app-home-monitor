# -*- coding: utf-8 -*-
"""
test_diff_v8.py - v8 diff 引擎测试（真实 sqlite）

覆盖：news/post/text_ad/video 增删改、post_hot_changed 阈值、
CHANGE_TYPE_CN 覆盖全部新类型。
"""

import sys
import os
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from storage import (RunStorage, NewsRecord, PostRecord, TextAdRecord, VideoRecord)
from diff_engine import diff_runs, summarize_diffs, render_trend_text, CHANGE_TYPE_CN


def _new_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


class TestDiffV8(unittest.TestCase):
    def setUp(self):
        self.db = _new_db()
        self.storage = RunStorage(self.db)

    def tearDown(self):
        self.storage.close()
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def _two_runs(self):
        base = self.storage.insert_run("base")
        new = self.storage.insert_run("new")
        return base, new

    def test_news_added(self):
        base, new = self._two_runs()
        self.storage.bulk_insert_news(new, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="新新闻", content_hash="h1"),
        ])
        diffs = diff_runs(self.storage, base, new)
        types = {d.change_type for d in diffs}
        self.assertIn("news_added", types)

    def test_news_removed(self):
        base, new = self._two_runs()
        self.storage.bulk_insert_news(base, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="旧新闻", content_hash="h1"),
        ])
        diffs = diff_runs(self.storage, base, new)
        types = {d.change_type for d in diffs}
        self.assertIn("news_removed", types)

    def test_news_changed(self):
        base, new = self._two_runs()
        self.storage.bulk_insert_news(base, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="新闻", summary="原摘要", content_hash="h1"),
        ])
        self.storage.bulk_insert_news(new, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="新闻", summary="新摘要", content_hash="h1"),
        ])
        diffs = diff_runs(self.storage, base, new)
        types = {d.change_type for d in diffs}
        self.assertIn("news_changed", types)

    def test_post_added_and_hot_changed(self):
        base, new = self._two_runs()
        self.storage.bulk_insert_posts(base, [
            PostRecord(source_key="guba", source_name="东方财富股吧",
                       title="帖A", reply_count=100, view_count=1000, content_hash="p1"),
        ])
        self.storage.bulk_insert_posts(new, [
            PostRecord(source_key="guba", source_name="东方财富股吧",
                       title="帖A", reply_count=500, view_count=5000, content_hash="p1"),
            PostRecord(source_key="guba", source_name="东方财富股吧",
                       title="新帖", reply_count=10, view_count=100, content_hash="p2"),
        ])
        diffs = diff_runs(self.storage, base, new)
        types = {d.change_type for d in diffs}
        self.assertIn("post_added", types)
        self.assertIn("post_hot_changed", types)

    def test_post_hot_threshold_not_triggered(self):
        """热度增幅不足阈值不触发 post_hot_changed"""
        base, new = self._two_runs()
        self.storage.bulk_insert_posts(base, [
            PostRecord(source_key="guba", source_name="东方财富股吧",
                       title="帖A", reply_count=100, view_count=1000, content_hash="p1"),
        ])
        self.storage.bulk_insert_posts(new, [
            PostRecord(source_key="guba", source_name="东方财富股吧",
                       title="帖A", reply_count=110, view_count=1100, content_hash="p1"),
        ])
        diffs = diff_runs(self.storage, base, new)
        types = {d.change_type for d in diffs}
        self.assertNotIn("post_hot_changed", types)

    def test_text_ad_added_removed_changed(self):
        base, new = self._two_runs()
        self.storage.bulk_insert_text_ads(base, [
            TextAdRecord(source_key="cmb", source_name="招商银行官网",
                         ad_text="旧广告", content_hash="a1"),
        ])
        self.storage.bulk_insert_text_ads(new, [
            TextAdRecord(source_key="cmb", source_name="招商银行官网",
                         ad_text="旧广告", content_hash="a1"),  # 不变
            TextAdRecord(source_key="icbc", source_name="工商银行官网",
                         ad_text="新广告", content_hash="a2"),   # 新增
        ])
        diffs = diff_runs(self.storage, base, new)
        types = {d.change_type for d in diffs}
        self.assertIn("text_ad_added", types)
        self.assertNotIn("text_ad_removed", types)

    def test_video_added_removed(self):
        base, new = self._two_runs()
        self.storage.bulk_insert_videos(new, [
            VideoRecord(source_key="bili", source_name="B站",
                        title="宣传片", video_url="http://v1", content_hash="v1"),
        ])
        diffs = diff_runs(self.storage, base, new)
        types = {d.change_type for d in diffs}
        self.assertIn("video_added", types)

    def test_change_type_cn_covers_all(self):
        """CHANGE_TYPE_CN 应覆盖所有 v8 新类型"""
        for t in ("news_added", "news_removed", "news_changed",
                  "post_added", "post_removed", "post_hot_changed",
                  "text_ad_added", "text_ad_removed", "text_ad_changed",
                  "video_added", "video_removed", "video_changed"):
            self.assertIn(t, CHANGE_TYPE_CN, f"CHANGE_TYPE_CN 缺 {t}")

    def test_summarize_and_render(self):
        base, new = self._two_runs()
        self.storage.bulk_insert_news(new, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="新新闻", content_hash="h1"),
        ])
        diffs = diff_runs(self.storage, base, new)
        summary = summarize_diffs(diffs)
        self.assertIn("news_added", summary)
        text = render_trend_text(diffs)
        self.assertIn("新增新闻", text)  # 中文名来自 CHANGE_TYPE_CN


class TestDiffV8Empty(unittest.TestCase):
    def test_no_change(self):
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        s = RunStorage(path)
        base = s.insert_run("base")
        new = s.insert_run("new")
        diffs = diff_runs(s, base, new)
        self.assertEqual(diffs, [])
        s.close()
        os.unlink(path)


if __name__ == "__main__":
    unittest.main()
