# -*- coding: utf-8 -*-
"""
test_source_registry.py - v8 多数据源注册表测试

覆盖：
- AppConfig source_type 默认值 + 新字段
- all_configs 合并（app + website + media + forum + social）
- website_of URL 派生（不重复 URL）
- resolve_sources 解析媒体/论坛/自媒体/基金公司/官网类别
- 旧 151 家配置零回归（字段合法性、key 唯一）
"""

import sys
import os
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import app_registry


class TestAppConfigSourceType(unittest.TestCase):
    def test_default_source_type_is_app(self):
        cfg = app_registry.get_app("tiantian_fund")
        self.assertEqual(cfg.source_type, "app")

    def test_new_fields_have_defaults(self):
        cfg = app_registry.get_app("tiantian_fund")
        self.assertEqual(cfg.list_selector, "")
        self.assertEqual(cfg.website_of, None)
        self.assertEqual(cfg.max_items, 20)
        self.assertEqual(cfg.ad_types, ["image"])


class TestAllConfigs(unittest.TestCase):
    def test_all_configs_contains_apps(self):
        all_src = app_registry.all_configs()
        self.assertIn("tiantian_fund", all_src)
        self.assertIn("cmb", all_src)

    def test_all_configs_contains_new_sources(self):
        all_src = app_registry.all_configs()
        self.assertIn("csb_cn", all_src)       # 媒体
        self.assertIn("guba_eastmoney", all_src)  # 论坛
        self.assertIn("thfund", all_src)       # 基金公司
        self.assertIn("wechat_oa", all_src)    # 自媒体
        self.assertIn("cmb_web", all_src)      # 官网

    def test_all_configs_count(self):
        all_src = app_registry.all_configs()
        self.assertGreaterEqual(len(all_src), 210)

    def test_website_of_url_derivation(self):
        """website_of 应复用既有 app 的 url，不产生重复 URL"""
        all_src = app_registry.all_configs()
        cmb_web = all_src["cmb_web"]
        self.assertEqual(cmb_web.source_type, "website")
        self.assertEqual(cmb_web.website_of, "cmb")
        # 与 cmb 同 url
        self.assertEqual(cmb_web.url, app_registry.get_app("cmb").url)

    def test_no_duplicate_urls_in_all(self):
        """非 website_of 数据源的 URL 去重（website_of 复用是设计使然）"""
        all_src = app_registry.all_configs()
        urls = {}
        for key, cfg in all_src.items():
            if not cfg.url:
                continue
            if cfg.website_of:
                continue  # website_of 复用 base app 的 url，允许重复
            if cfg.url in urls:
                self.fail(f"重复 URL: {cfg.url} ({urls[cfg.url]} 与 {key})")
            urls[cfg.url] = key

    def test_old_apps_still_valid(self):
        """旧 151 家 APP 字段仍合法"""
        for cfg in app_registry.APPS.values():
            self.assertTrue(cfg.key)
            self.assertTrue(cfg.name)
            self.assertTrue(cfg.category in app_registry.CATEGORY_ORDER[:14])
            self.assertIn(cfg.scrapable, ("full", "partial", "none"))


class TestCategoryOrder(unittest.TestCase):
    def test_new_categories_appended(self):
        self.assertIn("财经媒体", app_registry.CATEGORY_ORDER)
        self.assertIn("财经论坛", app_registry.CATEGORY_ORDER)
        self.assertIn("基金公司", app_registry.CATEGORY_ORDER)
        self.assertIn("自媒体", app_registry.CATEGORY_ORDER)

    def test_old_categories_unchanged_first(self):
        self.assertEqual(app_registry.CATEGORY_ORDER[0], "第三方销售")
        self.assertEqual(app_registry.CATEGORY_ORDER[13], "民营银行")


class TestResolveSources(unittest.TestCase):
    def test_resolve_all(self):
        r = app_registry.resolve_sources("all")
        self.assertGreaterEqual(len(r), 210)

    def test_resolve_media(self):
        r = app_registry.resolve_sources("财经媒体")
        self.assertTrue(r)
        self.assertTrue(all(c.source_type == "media" for c in r.values()))
        self.assertIn("csb_cn", r)

    def test_resolve_media_alias(self):
        r = app_registry.resolve_sources("媒体")
        self.assertIn("csb_cn", r)

    def test_resolve_forum(self):
        r = app_registry.resolve_sources("财经论坛")
        self.assertTrue(r)
        self.assertIn("guba_eastmoney", r)

    def test_resolve_fund_company(self):
        r = app_registry.resolve_sources("基金公司")
        self.assertIn("thfund", r)
        self.assertTrue(all(c.category == "基金公司" for c in r.values()))

    def test_resolve_social(self):
        r = app_registry.resolve_sources("自媒体")
        self.assertIn("wechat_oa", r)
        self.assertIn("bili_fund", r)

    def test_resolve_website(self):
        r = app_registry.resolve_sources("官网")
        self.assertIn("cmb_web", r)
        self.assertTrue(all(c.source_type == "website" for c in r.values()))

    def test_resolve_existing_app_key(self):
        """现有 app key 仍能解析（向后兼容）"""
        r = app_registry.resolve_sources("tiantian_fund")
        self.assertIn("tiantian_fund", r)

    def test_resolve_existing_name(self):
        """中文名仍能解析"""
        r = app_registry.resolve_sources("招商银行")
        self.assertIn("cmb", r)

    def test_resolve_mixed(self):
        r = app_registry.resolve_sources("财经媒体,天弘基金官网")
        self.assertIn("csb_cn", r)
        self.assertIn("thfund", r)

    def test_resolve_unknown(self):
        r = app_registry.resolve_sources("不存在的东西")
        self.assertEqual(r, {})


class TestWebsiteRegistry(unittest.TestCase):
    def test_website_configs_valid(self):
        from registry_websites import WEBSITE_CONFIGS
        for c in WEBSITE_CONFIGS:
            self.assertEqual(c.source_type, "website")
            self.assertTrue(c.key)
            self.assertTrue(c.name)
            self.assertIn(c.scrapable, ("full", "partial", "none"))

    def test_fund_company_configs_have_url(self):
        from registry_websites import WEBSITE_CONFIGS
        fund_cos = [c for c in WEBSITE_CONFIGS if c.category == "基金公司"]
        self.assertTrue(fund_cos)
        for c in fund_cos:
            # 有显式 url 或 website_of 派生均可
            self.assertTrue(c.url or c.website_of, f"{c.key} 缺 url 和 website_of")


class TestMediaRegistry(unittest.TestCase):
    def test_media_configs_valid(self):
        from registry_media import MEDIA_CONFIGS
        for c in MEDIA_CONFIGS:
            self.assertEqual(c.source_type, "media")
            self.assertEqual(c.category, "财经媒体")
            self.assertTrue(c.list_selector or c.item_selector)
            self.assertTrue(c.content_selector)
            self.assertGreater(c.max_items, 0)

    def test_media_count(self):
        from registry_media import MEDIA_CONFIGS
        self.assertGreaterEqual(len(MEDIA_CONFIGS), 10)


class TestForumRegistry(unittest.TestCase):
    def test_forum_configs_valid(self):
        from registry_forums import FORUM_CONFIGS
        for c in FORUM_CONFIGS:
            self.assertEqual(c.source_type, "forum")
            self.assertEqual(c.category, "财经论坛")
            self.assertTrue(c.list_selector)

    def test_forum_count(self):
        from registry_forums import FORUM_CONFIGS
        self.assertGreaterEqual(len(FORUM_CONFIGS), 5)


class TestSocialRegistry(unittest.TestCase):
    def test_social_configs_valid(self):
        from registry_social import SOCIAL_CONFIGS
        for c in SOCIAL_CONFIGS:
            self.assertEqual(c.source_type, "social")
            self.assertEqual(c.category, "自媒体")
            # 登录墙的应有 manual_hint
            if c.scrapable == "none":
                self.assertTrue(c.manual_hint, f"{c.key} 缺 manual_hint")

    def test_social_count(self):
        from registry_social import SOCIAL_CONFIGS
        self.assertGreaterEqual(len(SOCIAL_CONFIGS), 6)


if __name__ == "__main__":
    unittest.main()
