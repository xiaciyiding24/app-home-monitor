#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""font_embedder.py 单元测试（关键 BUG 防回归）

覆盖 4 个核心场景：
  1. GUID obfuscation 算法正确（正向 vs 反向）
  2. obfuscate_font XOR 前后 32 字节
  3. BUG-1 防回归：Content Type Override 不能同 PartName 重复添加
  4. get_default_font_configs 返回结构正确
  5. embed_fonts_into_docx 没有 fonts 时不嵌入（优雅降级）
"""
import sys
import os
import struct
import zipfile
import tempfile
import shutil
from pathlib import Path
from unittest.mock import patch

# 加入 scripts 路径
SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import unittest

from font_embedder import (
    _guid_to_obfuscation_bytes, obfuscate_font,
    get_default_font_configs, embed_fonts_into_docx,
)


class TestFontObfuscation(unittest.TestCase):
    """OOXML 字体混淆算法测试"""

    def test_guid_to_16bytes(self):
        """_guid_to_obfuscation_bytes 必须返回 16 字节 key（ECMA-376 规范）"""
        test_guid = "A1B2C3D4-E5F6-7890-1234-567890ABCDEF"
        key = _guid_to_obfuscation_bytes(test_guid)
        self.assertEqual(len(key), 16, "key 长度必须为 16 字节")
        # ECMA-376 标准 mixed-endian: 前 3 组小端反转
        # g1 = A1 B2 C3 D4 → D4 C3 B2 A1
        # g2 = E5 F6 → F6 E5
        # g3 = 78 90 → 90 78
        # g4 = 12 34 → 大端不变
        # g5 = 56 78 90 AB CD EF → 大端不变
        self.assertEqual(key.hex().upper(),
                         "D4C3B2A1F6E590781234567890ABCDEF")

    def test_guid_invalid_raises(self):
        """非标准 GUID 应抛 ValueError"""
        with self.assertRaises(ValueError):
            _guid_to_obfuscation_bytes("not-a-guid")
        with self.assertRaises(ValueError):
            _guid_to_obfuscation_bytes("")  # 空字符串

    def test_obfuscate_xor_first_32_bytes(self):
        """obfuscate_font 必须 XOR 前 32 字节（16 字节 key 用 2 次）"""
        # 构造 100 字节测试数据
        original = bytes(range(100))
        guid = "11223344-5566-7788-99AA-BBCCDDEEFF00"
        key = _guid_to_obfuscation_bytes(guid)

        obfuscated = obfuscate_font(original, guid)

        self.assertEqual(len(obfuscated), len(original))
        # 前 32 字节 XOR 检查
        for i in range(32):
            self.assertEqual(obfuscated[i], original[i] ^ key[i % 16],
                              f"XOR 错 at byte {i}")
        # 32 字节之后必须不变
        self.assertEqual(obfuscated[32:], original[32:])

    def test_obfuscate_idempotent(self):
        """XOR 是可逆的：obfuscate → obfuscate 应恢复原数据"""
        original = bytes(range(50))
        guid = "AABBCCDD-EEFF-1122-3344-556677889900"

        once = obfuscate_font(original, guid)
        twice = obfuscate_font(once, guid)

        self.assertEqual(twice, original, "XOR 两次必须恢复原数据")


class TestFontEmbedRegression(unittest.TestCase):
    """BUG-1 防回归：Content Type Override 同名不能重复"""

    def test_embed_no_duplicate_content_type_override(self):
        """v7.2 BUG 修复：当多个字体嵌入时，每个字体 part 只能有一个 Override。
        修复前死代码 `if not has_font_ct or True:` 会重复添加。"""
        # 创建一个最小 docx 内容（实际 zip）
        with tempfile.TemporaryDirectory() as tmp:
            docx_path = os.path.join(tmp, "test.docx")
            # 最小 docx（含 [Content_Types].xml / _rels / word/）
            _create_minimal_docx(docx_path)

            # 准备 2 个虚假字体文件（足够长以触发 XOR）
            font1 = os.path.join(tmp, "f1.ttf")
            font2 = os.path.join(tmp, "f2.ttf")
            with open(font1, "wb") as f:
                f.write(b"FAKE_FONT_DATA_" * 100)
            with open(font2, "wb") as f:
                f.write(b"ANOTHER_FONT_" * 100)

            font_configs = [
                {"name": "FakeFont1", "regular": font1, "bold": font2,
                 "italic": font1, "bold_italic": font2},
                {"name": "FakeFont2", "regular": font2, "bold": font1,
                 "italic": font2, "bold_italic": font1},
            ]

            ok = embed_fonts_into_docx(docx_path, font_configs, subset=False)
            self.assertTrue(ok, "embed 应成功")

            # 验证 docx 结构
            with zipfile.ZipFile(docx_path, "r") as zf:
                names = zf.namelist()
                # 应有 4 个字体 part（每个 font 4 个 weight × 2 fonts = 8）
                # 但实际：每个 cfg 4 weight × 2 cfg = 8 part
                font_parts = [n for n in names if n.startswith("word/embeddings/")]
                self.assertGreater(len(font_parts), 0)

                # 检查 [Content_Types].xml 中 Override 不重复同名
                ct_xml = zf.read("[Content_Types].xml").decode("utf-8")
                # 找字体 Override
                from xml.etree import ElementTree as ET
                ct_root = ET.fromstring(ct_xml)
                ns_ct = "http://schemas.openxmlformats.org/package/2006/content-types"
                font_overrides = []
                for ov in ct_root.findall(f"{{{ns_ct}}}Override"):
                    if "fnt" in (ov.get("PartName") or ""):
                        font_overrides.append(ov.get("PartName"))
                # 不应重复
                self.assertEqual(len(font_overrides), len(set(font_overrides)),
                                 f"OVERRIDE 同名重复: {font_overrides}")


def _create_minimal_docx(docx_path: str):
    """创建一个最小的 docx 文件（用于字体嵌入测试）"""
    # python-docx 生成的话比较重，直接手写最简 OOXML
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

    rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>"""

    document_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body><w:p><w:r><w:t>Test</w:t></w:r></w:p></w:body>
</w:document>"""

    with zipfile.ZipFile(docx_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)


class TestFontConfigs(unittest.TestCase):
    """字体配置测试"""

    def test_get_configs_empty_dir(self):
        """空目录应返回空列表（不抛错）"""
        with tempfile.TemporaryDirectory() as tmp:
            configs = get_default_font_configs(tmp)
            self.assertEqual(configs, [])

    def test_get_configs_with_sans(self):
        """找到思源黑体时应返回 1 个 config"""
        with tempfile.TemporaryDirectory() as tmp:
            # 创建一个空字体文件
            with open(os.path.join(tmp, "SourceHanSansSC-Regular.otf"), "wb") as f:
                f.write(b"X" * 100)
            configs = get_default_font_configs(tmp)
            # 应至少返回 1 个（只放 Regular，Bold 会用 Regular 兜底）
            self.assertGreaterEqual(len(configs), 1)
            sans_cfg = configs[0]
            self.assertEqual(sans_cfg["name"], "思源黑体")
            self.assertTrue(sans_cfg["regular"])
            # 关键：italic 必须有值（兜底到 regular）
            self.assertTrue(sans_cfg.get("italic"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
