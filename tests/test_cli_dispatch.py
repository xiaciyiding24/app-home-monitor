# -*- coding: utf-8 -*-
"""CLI 与统一采集分派回归测试。

覆盖：
- collector 把 APP 分组以 dict 传给 scrape_apps（v8 采集真实 APP 不崩）
- --query 不应触发 auto_install（读库模式不装浏览器/OCR/字体）
"""

import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))


class TestCollectorDispatch(unittest.TestCase):
    def test_app_group_passed_as_dict_to_scrape_apps(self):
        from app_registry import get_app
        from collector import collect_sources

        cfg = get_app("tiantian_fund")
        with mock.patch("scraper.scrape_apps", return_value=[]) as mocked:
            collect_sources({"tiantian_fund": cfg}, "data", headless=True)

        self.assertEqual(mocked.call_count, 1)
        args, _ = mocked.call_args
        self.assertIsInstance(args[0], dict)
        self.assertEqual(list(args[0]), ["tiantian_fund"])


class TestQuerySkipsAutoInstall(unittest.TestCase):
    def test_query_does_not_call_auto_install(self):
        import run

        fake_auto_install = types.ModuleType("_auto_install")

        def _fail_if_called():
            raise AssertionError("--query 不应触发 auto_install")

        fake_auto_install.auto_install = _fail_if_called
        with mock.patch.object(sys, "argv", ["run.py", "--query", "--db", ":memory:"]), \
                mock.patch.dict(sys.modules, {"_auto_install": fake_auto_install}):
            run.main()


if __name__ == "__main__":
    unittest.main()
