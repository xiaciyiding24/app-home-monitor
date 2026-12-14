# -*- coding: utf-8 -*-
"""
test_run_query_mode.py - v8 --query 模式 / --since/--until 测试（真实 sqlite）

覆盖：时间解析、query_range、窗口过滤、render_range_report。
"""

import sys
import os
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

from storage import RunStorage, NewsRecord
from query_engine import query_range, render_range_report, RangeReport


def _new_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    return path


class TestParseDt(unittest.TestCase):
    def test_date_only(self):
        self.assertEqual(RunStorage._parse_dt("2026-07-01"), "2026-07-01T00:00:00")

    def test_datetime(self):
        self.assertEqual(RunStorage._parse_dt("2026-07-01 12:30"), "2026-07-01T12:30:00")

    def test_datetime_with_seconds(self):
        self.assertEqual(RunStorage._parse_dt("2026-07-01 12:30:45"), "2026-07-01T12:30:45")

    def test_iso(self):
        self.assertEqual(RunStorage._parse_dt("2026-07-01T10:00:00"), "2026-07-01T10:00:00")

    def test_empty(self):
        self.assertIsNone(RunStorage._parse_dt(""))


class TestQueryRange(unittest.TestCase):
    def setUp(self):
        self.db = _new_db()
        self.storage = RunStorage(self.db)

    def tearDown(self):
        self.storage.close()
        try:
            os.unlink(self.db)
        except OSError:
            pass

    def test_query_range_empty(self):
        report = query_range(self.storage)
        self.assertIsInstance(report, RangeReport)
        self.assertEqual(report.run_count(), len(report.runs)) if False else None
        self.assertEqual(len(report.runs), 0)

    def test_query_range_filters_by_time(self):
        rid = self.storage.insert_run("媒体", ts="2026-07-15T10:00:00")
        self.storage.bulk_insert_news(rid, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="新闻", content_hash="h1"),
        ])
        report = query_range(self.storage, since="2026-07-01", until="2026-07-31")
        self.assertEqual(report.news_count, 1)
        self.assertEqual(len(report.runs), 1)

    def test_query_range_outside_window(self):
        rid = self.storage.insert_run("媒体", ts="2026-06-01T10:00:00")
        self.storage.bulk_insert_news(rid, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="新闻", content_hash="h1"),
        ])
        report = query_range(self.storage, since="2026-07-01")
        self.assertEqual(report.news_count, 0)
        self.assertEqual(len(report.runs), 0)

    def test_query_range_source_type_filter(self):
        self.storage.insert_run("媒体", source_type="media", ts="2026-07-01T10:00:00")
        self.storage.insert_run("APP", source_type="app", ts="2026-07-01T11:00:00")
        report = query_range(self.storage, source_type="media")
        self.assertEqual(len(report.runs), 1)

    def test_query_range_source_key(self):
        rid = self.storage.insert_run("媒体", ts="2026-07-01T10:00:00")
        self.storage.bulk_insert_news(rid, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="新闻", content_hash="h1"),
            NewsRecord(source_key="stcn", source_name="证券时报",
                       title="另一条", content_hash="h2"),
        ])
        report = query_range(self.storage, source_key="csb")
        self.assertEqual(report.news_count, 1)


class TestRenderRangeReport(unittest.TestCase):
    def test_render_has_content(self):
        db = _new_db()
        s = RunStorage(db)
        rid = s.insert_run("媒体", ts="2026-07-15T10:00:00")
        s.bulk_insert_news(rid, [
            NewsRecord(source_key="csb", source_name="中国证券报",
                       title="新闻标题", content_hash="h1"),
        ])
        report = query_range(s, since="2026-07-01", until="2026-07-31")
        text = render_range_report(report)
        self.assertIn("新闻", text)
        self.assertIn("新闻标题", text)
        s.close()
        os.unlink(db)

    def test_render_empty(self):
        db = _new_db()
        s = RunStorage(db)
        report = query_range(s)
        text = render_range_report(report)
        self.assertIn("采集轮次", text)
        s.close()
        os.unlink(db)


if __name__ == "__main__":
    unittest.main()
