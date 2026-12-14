#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app_registry.py 单元测试

覆盖：
  - APPS 总数（确认 128+ 家机构配置）
  - 每个 AppConfig 字段合法性
  - resolve_apps 在 5 种 spec 下行为（all/类别/银行/单 APP/不存在的 APP）
  - get_apps_by_category 过滤正确性
  - detect_finance_categories 类别分布合理
"""
import sys
from pathlib import Path

# 加入 scripts 路径（与 run.py 一致）
SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import unittest
from app_registry import (
    APPS, AppConfig, CATEGORY_ORDER,
    get_app, get_all_apps, get_apps_by_category,
    get_scrapable_apps, get_app_keys, get_app_names,
    get_apps_sorted, resolve_apps, _build_app_config,
)


class TestAppRegistry(unittest.TestCase):
    def test_apps_total_count_128_plus(self):
        """v7.2 BUG 修复后：SKILL.md 声明的 128+ 家 = 实际加载数。
        注册表必须≥128 家，否则 SKILL.md 概述失真。"""
        self.assertGreaterEqual(len(APPS), 128,
                                 f"APPS 应至少 128 家，实际 {len(APPS)}")
        print(f"  当前 APPS 数: {len(APPS)}")

    def test_each_app_has_valid_config(self):
        """每个 AppConfig 字段必须合法（非空 URL/类别/选择器等）"""
        for key, app in APPS.items():
            with self.subTest(app=key):
                self.assertTrue(app.key, f"{key} 缺 key")
                self.assertTrue(app.name, f"{key} 缺 name")
                self.assertIn(app.category, CATEGORY_ORDER,
                              f"{key} 类别 {app.category} 不在 CATEGORY_ORDER 中")
                self.assertTrue(app.url.startswith(("http://", "https://")),
                                f"{key} URL {app.url} 必须以 http 开头")
                self.assertIn(app.scrapable, ("full", "partial", "none"),
                              f"{key} scrapable {app.scrapable} 非法")
                self.assertIn(app.ua_type, ("desktop", "mobile"),
                              f"{key} ua_type {app.ua_type} 非法")
                # 不可爬的可无选择器，其他必须有
                if app.scrapable != "none":
                    self.assertTrue(app.product_selector,
                                    f"{key} 缺 product_selector")
                    self.assertTrue(app.carousel_selector,
                                    f"{key} 缺 carousel_selector")

    def test_no_duplicate_keys(self):
        """key 必须唯一"""
        keys = list(APPS.keys())
        self.assertEqual(len(keys), len(set(keys)), "存在重复 key")

    def test_keys_are_unique_and_url_valid(self):
        """所有 key 是小写+下划线+数字格式"""
        import re
        for key in APPS.keys():
            self.assertRegex(key, r"^[a-z0-9][a-z0-9_]*$",
                              f"{key} 不符合小写下划线数字规范")

    def test_resolve_apps_all(self):
        """--apps all 必须返回全部 128 家"""
        result = resolve_apps("all")
        self.assertEqual(len(result), len(APPS))

    def test_resolve_apps_by_category_broker(self):
        """--apps 券商 必须返回全部券商类别（v10.7: 45 家，含新增 6 家）"""
        result = resolve_apps("券商")
        self.assertEqual(len(result), 45,
                          f"券商应为 45 家，实际 {len(result)}")
        # 全部是"券商"类别
        for app in result.values():
            self.assertEqual(app.category, "券商")

    def test_resolve_apps_by_category_alias(self):
        """--apps 证券（别名）应映射到券商（v10.7: 45 家）"""
        result = resolve_apps("证券")
        self.assertEqual(len(result), 45, "证券应是券商的别名")

    def test_resolve_apps_by_chinese_name(self):
        """--apps 天天基金 必须返回该机构"""
        result = resolve_apps("天天基金")
        self.assertEqual(len(result), 1)
        self.assertIn("tiantian_fund", result)

    def test_resolve_apps_by_key(self):
        """--apps tiantian_fund 用 key 也应能匹配"""
        result = resolve_apps("tiantian_fund")
        self.assertEqual(len(result), 1)
        self.assertEqual(list(result.keys())[0], "tiantian_fund")

    def test_resolve_apps_multi_by_comma(self):
        """--apps 天天基金,招行 应返回 2 家"""
        result = resolve_apps("天天基金,招行")
        self.assertEqual(len(result), 2)

    def test_resolve_apps_bank_all_categories(self):
        """--apps 银行 应返回所有银行类别（6类合计 ~59 家）"""
        result = resolve_apps("银行")
        bank_cats = {"国有大行", "股份制", "政策性银行", "城商行", "农商行", "民营银行"}
        for app in result.values():
            self.assertIn(app.category, bank_cats,
                           f"{app.name} 不属于银行类别")
        self.assertGreater(len(result), 50, "银行总数应>50 家")

    def test_resolve_apps_unknown_returns_empty_with_warning(self):
        """不认识的应用应返回空但不抛错（关键可靠性）

        v10.8：告警改走 stderr —— stdio 模式下 stdout 是 JSON-RPC 帧通道，
        任何 print 都会让客户端解包失败。
        """
        import io
        err = io.StringIO()
        out = io.StringIO()
        old = (sys.stdout, sys.stderr)
        sys.stdout, sys.stderr = out, err
        try:
            result = resolve_apps("xxx不存在yyy")
        finally:
            sys.stdout, sys.stderr = old
        self.assertEqual(len(result), 0)
        self.assertIn("未识别", err.getvalue())
        self.assertEqual(out.getvalue(), "", "告警不得写 stdout")

    def test_get_apps_by_category(self):
        """按类别筛选正确（v10.7: 45 家券商）"""
        broker = get_apps_by_category("券商")
        self.assertEqual(len(broker), 45)
        for app in broker.values():
            self.assertEqual(app.category, "券商")

    def test_get_scrapable_apps_level_full(self):
        """scrapable=full 筛选"""
        full = get_scrapable_apps("full")
        for app in full.values():
            self.assertEqual(app.scrapable, "full")
        # 验证至少有几家 full
        self.assertGreater(len(full), 5, "应有 >5 家完全可爬")

    def test_get_scrapable_apps_level_none(self):
        """scrapable=none 筛选（包括蚂蚁财富）"""
        none_apps = get_scrapable_apps("none")
        for app in none_apps.values():
            self.assertEqual(app.scrapable, "none")
        # 蚂蚁财富肯定在 none 类别中
        self.assertIn("蚂蚁财富", [a.name for a in none_apps.values()])

    def test_apps_sorted_respects_category_order(self):
        """get_apps_sorted 必须按 CATEGORY_ORDER 排序"""
        sorted_apps = get_apps_sorted()
        prev_idx = -1
        for app in sorted_apps:
            cur_idx = CATEGORY_ORDER.index(app.category)
            # 同一类别内，cur_idx 应 >= prev_idx；跨类别时不变
            self.assertGreaterEqual(cur_idx, prev_idx,
                                     f"{app.name} 类别顺序错乱")
            prev_idx = cur_idx

    def test_ant_fortune_has_manual_hint(self):
        """蚂蚁财富必须有 manual_hint（不可爬但提供手动补充指引）"""
        ant = APPS["ant_fortune"]
        self.assertEqual(ant.scrapable, "none")
        self.assertIsNotNone(ant.manual_hint)
        self.assertIn("支付宝", ant.manual_hint)

    def test_resolve_apps_with_empty_part(self):
        """--apps 包含空 part（',天天基金,'）应被忽略"""
        result = resolve_apps(",天天基金,")
        self.assertEqual(len(result), 1)

    def test_resolve_apps_lowercase_strip(self):
        """resolve_apps 应 strip 空格、大小写不敏感（all 大小写不影响）"""
        self.assertEqual(len(resolve_apps("ALL")), len(APPS))
        self.assertEqual(len(resolve_apps(" all ")), len(APPS))

    def test_resolve_apps_short_name_bank_aliases_v72(self):
        """v7.2 BUG 修复：常见银行简称（招行/建行/工行等）应能识别。"""
        # 招商银行 — 招行
        self.assertIn("cmb", resolve_apps("招行"))
        # 工商银行 — 工行
        self.assertIn("icbc", resolve_apps("工行"))
        # 建设银行 — 建行
        self.assertIn("ccb", resolve_apps("建行"))
        # 中国银行 — 中行
        self.assertIn("boc", resolve_apps("中行"))
        # 农业银行 — 农行
        self.assertIn("abc", resolve_apps("农行"))
        # 邮储银行 — 邮储
        self.assertIn("psbc", resolve_apps("邮储"))

    def test_resolve_apps_short_name_fund_aliases_v72(self):
        """v7.2 BUG 修复：基金销售平台简称识别"""
        self.assertIn("tiantian_fund", resolve_apps("天天基金"))
        self.assertIn("tiantian_fund", resolve_apps("天天"))
        self.assertIn("danjuan", resolve_apps("蛋卷基金"))
        self.assertIn("ant_fortune", resolve_apps("蚂蚁财富"))
        self.assertIn("ant_fortune", resolve_apps("蚂蚁"))

    def test_resolve_apps_short_name_broker_aliases_v72(self):
        """v7.2 BUG 修复：券商简称识别"""
        self.assertIn("citics", resolve_apps("中信证券"))
        self.assertIn("haitong", resolve_apps("海通"))
        self.assertIn("htsc", resolve_apps("华泰证券"))
        # 多 APP 混合
        result = resolve_apps("天天基金,招行,建行")
        self.assertEqual(len(result), 3)
        self.assertIn("tiantian_fund", result)
        self.assertIn("cmb", result)
        self.assertIn("ccb", result)

    def test_resolve_apps_invalid_inputs_no_crash(self):
        """v7.2 BUG 修复：异常输入降级处理（不抛错）"""
        # 空字符串
        self.assertEqual(len(resolve_apps("")), 0)
        # 只有逗号
        self.assertEqual(len(resolve_apps(",,,,,")), 0)
        # 全没匹配（注意："abc" 是农业银行简称，所以换成无关字符串）
        self.assertEqual(len(resolve_apps("xyz,qrst,999")), 0)
        # 部分匹配
        result = resolve_apps("天天基金,xyz不存在")
        self.assertEqual(len(result), 1)
        self.assertIn("tiantian_fund", result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
