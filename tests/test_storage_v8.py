# -*- coding: utf-8 -*-
"""
test_storage_v8.py - v8 存储层测试（真实 sqlite 临时文件）

覆盖：新表建表、bulk 写入单事务、迁移幂等（老 db 加列）、
时间范围查询、七表 UNION 找到新闻独占 run。
"""

import sys
import os
import sqlite3
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from storage import (RunStorage, NewsRecord, PostRecord, TextAdRecord,
                     VideoRecord, save_results_to_storage)


def _new_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


class TestStorageV8(unittest.TestCase):
    def setUp(self):
        self.db = _new_db()
        self.storage = RunStorage(self.db)

    def tearDown(self):
        self.storage.close()
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_new_tables_created(self):
        conn = self.storage._get_conn()
        for table in ("news", "posts", "text_ads", "videos"):
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchall()
            self.assertTrue(rows, f"表 {table} 未创建")

    def test_bulk_insert_news(self):
        rid = self.storage.insert_run("媒体")
        n = self.storage.bulk_insert_news(rid, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="标题A", content_hash="h1"),
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="标题B", content_hash="h2"),
        ])
        self.assertEqual(n, 2)
        news = self.storage.get_news_in_range()
        self.assertEqual(len(news), 2)

    def test_bulk_insert_posts(self):
        rid = self.storage.insert_run("论坛")
        n = self.storage.bulk_insert_posts(rid, [
            PostRecord(source_key="guba", source_name="东方财富股吧",
                       title="帖A", reply_count=100, view_count=5000, content_hash="p1"),
        ])
        self.assertEqual(n, 1)
        posts = self.storage.get_posts_in_range()
        self.assertEqual(posts[0]["reply_count"], 100)

    def test_bulk_insert_text_ads(self):
        rid = self.storage.insert_run("官网")
        n = self.storage.bulk_insert_text_ads(rid, [
            TextAdRecord(source_key="cmb", source_name="招商银行官网",
                         ad_text="限时理财", content_hash="a1"),
        ])
        self.assertEqual(n, 1)

    def test_bulk_insert_videos(self):
        rid = self.storage.insert_run("视频")
        n = self.storage.bulk_insert_videos(rid, [
            VideoRecord(source_key="bili", source_name="B站",
                        title="宣传片", video_url="http://x", content_hash="v1"),
        ])
        self.assertEqual(n, 1)
        videos = self.storage.get_videos_in_range()
        self.assertEqual(videos[0]["title"], "宣传片")

    def test_empty_bulk_is_safe(self):
        rid = self.storage.insert_run("空")
        self.assertEqual(self.storage.bulk_insert_news(rid, []), 0)
        self.assertEqual(self.storage.bulk_insert_posts(rid, []), 0)
        self.assertEqual(self.storage.bulk_insert_text_ads(rid, []), 0)

    def test_get_runs_in_range_by_source_type(self):
        self.storage.insert_run("媒体1", source_type="media")
        self.storage.insert_run("app1", source_type="app")
        media_runs = self.storage.get_runs_in_range(source_type="media")
        self.assertEqual(len(media_runs), 1)
        self.assertEqual(media_runs[0].source_type, "media")

    def test_get_news_in_range_with_run_join(self):
        rid = self.storage.insert_run("媒体", ts="2026-07-30T10:00:00")
        self.storage.bulk_insert_news(rid, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="标题", content_hash="h1"),
        ])
        news = self.storage.get_news_in_range(since="2026-07-01", until="2026-08-31")
        self.assertEqual(len(news), 1)
        # 范围外
        news_out = self.storage.get_news_in_range(since="2026-09-01")
        self.assertEqual(len(news_out), 0)

    def test_get_diffs_in_range(self):
        base = self.storage.insert_run("base", ts="2026-07-01T10:00:00")
        new = self.storage.insert_run("new", ts="2026-07-02T10:00:00")
        self.storage.insert_diff(base, new, "csb", "news_added", {"title": "t"})
        diffs = self.storage.get_diffs_in_range(since="2026-07-01", until="2026-07-31")
        self.assertEqual(len(diffs), 1)
        self.assertEqual(diffs[0]["payload"]["title"], "t")

    def test_list_runs_finds_news_only_run(self):
        """新闻独占的 run 应能被 list_runs(app_key) 找到（七表 UNION）"""
        rid = self.storage.insert_run("媒体")
        self.storage.bulk_insert_news(rid, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="标题", content_hash="h1"),
        ])
        runs = self.storage.list_runs(app_key="csb")
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0].id, rid)

    def test_get_latest_run_finds_post_run(self):
        rid = self.storage.insert_run("论坛")
        self.storage.bulk_insert_posts(rid, [
            PostRecord(source_key="guba", source_name="东方财富股吧",
                       title="帖A", content_hash="p1"),
        ])
        latest = self.storage.get_latest_run(app_key="guba")
        self.assertIsNotNone(latest)
        self.assertEqual(latest.id, rid)


class TestMigration(unittest.TestCase):
    def setUp(self):
        self.db = _new_db()

    def tearDown(self):
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_old_db_gets_new_columns(self):
        """老版本 db（无 source_type 列）打开时自动迁移"""
        path = _new_db()
        # 手工构造老 schema（无 source_type 列的 runs）
        conn = sqlite3.connect(path)
        conn.execute("""
            CREATE TABLE runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                apps_spec TEXT NOT NULL,
                word_path TEXT,
                success_count INTEGER DEFAULT 0,
                failure_count INTEGER DEFAULT 0,
                duration_sec REAL DEFAULT 0,
                note TEXT
            )
        """)
        conn.commit()
        conn.close()

        # 用 RunStorage 打开应自动迁移
        storage = RunStorage(path)
        cols = storage._columns(storage._get_conn(), "runs")
        self.assertIn("source_type", cols)
        storage.close()
        os.unlink(path)

    def test_migration_idempotent(self):
        """重复打开不报错"""
        storage = RunStorage(self.db)
        storage.close()
        storage2 = RunStorage(self.db)
        cols = storage2._columns(storage2._get_conn(), "runs")
        self.assertIn("source_type", cols)
        storage2.close()


class TestSaveResultsV8(unittest.TestCase):
    def setUp(self):
        self.db = _new_db()
        self.storage = RunStorage(self.db)

    def tearDown(self):
        self.storage.close()
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_save_news_posts_ads(self):
        from dataclasses import dataclass, field
        from typing import List

        @dataclass
        class R:
            app_key: str = ""
            app_name: str = ""
            products: List = field(default_factory=list)
            carousel_frames: List = field(default_factory=list)
            page_modules: List = field(default_factory=list)
            news: List = field(default_factory=list)
            posts: List = field(default_factory=list)
            text_ads: List = field(default_factory=list)
            videos: List = field(default_factory=list)

        @dataclass
        class N:
            title: str = ""
            summary: str = ""
            content_hash: str = ""

        r = R(app_key="csb", app_name="中国证券报",
              news=[N(title="标题", summary="摘要")])
        storage = self.storage
        rid = storage.insert_run("测试")
        counts = save_results_to_storage(storage, rid, [r])
        self.assertEqual(counts["news"], 1)
        self.assertIn("text_ads", counts)
        self.assertIn("posts", counts)
        self.assertIn("videos", counts)


if __name__ == "__main__":
    unittest.main()
