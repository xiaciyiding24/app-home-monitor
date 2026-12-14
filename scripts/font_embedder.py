# -*- coding: utf-8 -*-
"""
font_embedder.py - OOXML 字体嵌入（将字体文件嵌入 docx 内部）

填补现有 skill 生态的真空地带：python-docx 和 docx-js 都不原生支持字体嵌入。
本模块手动操作 OOXML XML，将开源字体（思源黑体/思源宋体）嵌入 docx，
确保文档在任何机器打开都不缺字体，彻底解决"打开缺字体"和"导出报错"问题。

OOXML 字体嵌入原理（ECMA-376 规范）：
1. 字体文件需做 obfuscation（混淆）：用 GUID 派生的16字节密钥 XOR 字体前32字节
2. 混淆后的字体存入 word/embeddings/fntN.odttf
3. word/fontTable.xml 中对应 <w:font> 添加 <w:embedRegular r:id="rIdX"/> 等
4. word/_rels/fontTable.xml.rels 添加字体 part 关系
5. [Content_Types].xml 添加字体 mime 类型

字体来源：思源黑体/思源宋体（SIL OFL 协议，开源可商用可嵌入）
"""

import os
import uuid
import struct
import shutil
import zipfile
import tempfile
from io import BytesIO
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

# OOXML 命名空间
NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PR = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CT = "http://schemas.openxmlformats.org/package/2006/content-types"

ET.register_namespace("w", NS_W)
ET.register_namespace("r", NS_R)
ET.register_namespace("rel", NS_PR)

# obfuscated OpenType 字体的 Content Type
FONT_CONTENT_TYPE = "application/vnd.open-truetype-font"
# 字体关系类型
FONT_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"


def _guid_to_obfuscation_bytes(guid_str: str) -> bytes:
    """将 GUID 字符串转为 obfuscation 用的16字节密钥

    OOXML 规范要求 GUID 按 mixed-endian 解析：
    - 前3组（4字节+2字节+2字节）按小端反转
    - 后2组（2字节+6字节）按大端不变

    例: "A1B2C3D4-E5F6-7890-1234-567890ABCDEF"
    -> 字节: D4 C3 B2 A1 | F6 E5 | 90 78 | 12 34 | 56 78 90 AB CD EF
    """
    # 去掉花括号，按连字符分组
    g = guid_str.strip("{}")
    groups = g.split("-")
    if len(groups) != 5:
        raise ValueError(f"无效GUID格式: {guid_str}")

    # 解析各组为字节
    g1 = bytes.fromhex(groups[0])  # 4字节
    g2 = bytes.fromhex(groups[1])  # 2字节
    g3 = bytes.fromhex(groups[2])  # 2字节
    g4 = bytes.fromhex(groups[3])  # 2字节
    g5 = bytes.fromhex(groups[4])  # 6字节

    # 前3组反转（小端->大端），后2组不变
    key = g1[::-1] + g2[::-1] + g3[::-1] + g4 + g5
    if len(key) != 16:
        raise ValueError(f"obfuscation密钥长度错误: {len(key)}")
    return key


def obfuscate_font(font_data: bytes, guid_str: str) -> bytes:
    """对字体数据做 obfuscation（混淆）

    用 GUID 派生的16字节密钥 XOR 字体文件前32字节（16字节用2次）
    """
    key = _guid_to_obfuscation_bytes(guid_str)
    data = bytearray(font_data)
    # XOR 前32字节
    for i in range(min(32, len(data))):
        data[i] ^= key[i % 16]
    return bytes(data)


def _subset_font(font_path: str, chars: str = "") -> Optional[bytes]:
    """子集化字体（可选，需 fonttools）

    保留常用汉字+ASCII，减小嵌入体积。
    缺失 fonttools 时返回 None，调用方降级为完整字体。
    """
    try:
        from fontTools import subset
        from fontTools.ttLib import TTFont
    except ImportError:
        return None

    # 默认保留 GB2312 常用字 + ASCII + 标点
    if not chars:
        chars = (
            "abcdefghijklmnopqrstuvwxyz"
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
            "0123456789"
            " !\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~"
            "的一是不了在有人我他这中大为上来个国地到以说时要就出会可也你对生能而子那得于着下自之年过发后作里用道行所然家种事成方多经么去法学如都同现当没动面起看定天分还进好小部其些主样理心她本前开但因只从想实日军者意无力它与长把机十民第公此已工使情明性知全三又关点正业外将两高间由问很最重并物手应战向头文体政美相见被利什二等产或新己制身果加西斯月话合回特代内信表化老给世位次度门任常先海通教儿原东声提立及比员解水名真论处走义各入几口认条平系气题活尔更别打女变四神总何电数安少报才结反受目太量再感建务做接必场件计管期市直德资命山金指克许统区保至队形社便空决治展马科司五基眼书非则听白却界达光放强即像难且权思王象完设式色路记南品住告类求据程北边死张该交规万取拉格望觉术领共确传师观清今切院让识候带导争运飞风步改收根干造言联持组每济车亲极林服快办议往元英士证近失转夫令准布始怎呢存未远叫野约式近况"
        )

    try:
        font = TTFont(font_path)
        options = subset.Options()
        options.desubroutinize = True
        subsetter = subset.Subsetter(options)
        subsetter.populate(text=chars)
        subsetter.subset(font)
        buf = BytesIO()
        font.save(buf)
        return buf.getvalue()
    except Exception as e:
        print(f"  ⚠️ 字体子集化失败 ({type(e).__name__}: {e})，将使用完整字体")
        return None


def _read_font_bytes(font_path: str, subset: bool = False) -> bytes:
    """读取字体文件字节（可选子集化）"""
    with open(font_path, "rb") as f:
        data = f.read()
    if subset:
        subsetted = _subset_font(font_path)
        if subsetted:
            print(f"  字体子集化: {len(data)} -> {len(subsetted)} 字节")
            return subsetted
    return data


def _find_or_create_font_element(font_table_root, font_name: str):
    """在 fontTable.xml 中查找或创建指定字体的 <w:font> 元素"""
    for font_el in font_table_root.findall(f"{{{NS_W}}}font"):
        name_attr = font_el.get(f"{{{NS_W}}}name")
        if name_attr == font_name:
            return font_el, False  # 已存在
    # 创建新的 <w:font>
    new_font = ET.SubElement(font_table_root, f"{{{NS_W}}}font")
    new_font.set(f"{{{NS_W}}}name", font_name)
    return new_font, True


def embed_fonts_into_docx(
    docx_path: str,
    font_configs: List[Dict],
    subset: bool = False,
) -> bool:
    """将字体嵌入到已生成的 docx 文件中

    Args:
        docx_path: docx 文件路径（将被原地修改）
        font_configs: 字体配置列表，每项：
            {
                "name": "思源黑体",          # 字体名（与文档中使用的字体名一致）
                "regular": "path.ttf",        # Regular 字体文件路径
                "bold": "path_bold.ttf",       # Bold（可选）
                "italic": "path_italic.ttf",   # Italic（可选）
                "bold_italic": "path_bi.ttf",  # BoldItalic（可选）
            }
        subset: 是否子集化字体以减小体积（需 fonttools）

    Returns:
        True 成功，False 失败
    """
    if not os.path.exists(docx_path):
        print(f"  ❌ docx文件不存在: {docx_path}")
        return False

    # 临时工作目录
    work_dir = tempfile.mkdtemp(prefix="font_embed_")
    try:
        # 1. 解压 docx
        with zipfile.ZipFile(docx_path, "r") as zf:
            zf.extractall(work_dir)

        # 2. 准备 embeddings 目录
        embeddings_dir = os.path.join(work_dir, "word", "embeddings")
        os.makedirs(embeddings_dir, exist_ok=True)

        # 3. 读取并修改 fontTable.xml
        font_table_path = os.path.join(work_dir, "word", "fontTable.xml")
        if not os.path.exists(font_table_path):
            # python-docx 默认应生成 fontTable.xml，若无则创建
            print("  ⚠️ fontTable.xml 不存在，创建新的")
            root = ET.Element(f"{{{NS_W}}}fonts")
            root.set(f"{{{NS_W}}}count", "0")
        else:
            tree = ET.parse(font_table_path)
            root = tree.getroot()

        # 4. 读取并修改 fontTable.xml.rels
        rels_path = os.path.join(work_dir, "word", "_rels", "fontTable.xml.rels")
        if os.path.exists(rels_path):
            rels_tree = ET.parse(rels_path)
            rels_root = rels_tree.getroot()
        else:
            # 创建新的 rels 文件
            os.makedirs(os.path.join(work_dir, "word", "_rels"), exist_ok=True)
            rels_root = ET.Element(f"{{{NS_PR}}}Relationships")

        # 找出当前最大 rId
        existing_rids = []
        for rel in rels_root.findall(f"{{{NS_PR}}}Relationship"):
            rid = rel.get("Id", "")
            if rid.startswith("rId"):
                try:
                    existing_rids.append(int(rid[3:]))
                except ValueError:
                    pass
        next_rid = max(existing_rids) + 1 if existing_rids else 1

        # 5. 读取并修改 [Content_Types].xml
        ct_path = os.path.join(work_dir, "[Content_Types].xml")
        ct_tree = ET.parse(ct_path)
        ct_root = ct_tree.getroot()

        # 检查是否已有字体 Content Type
        has_font_ct = False
        for override in ct_root.findall(f"{{{NS_CT}}}Override"):
            if FONT_CONTENT_TYPE in (override.get("ContentType", "")):
                has_font_ct = True
                break

        font_part_num = 1

        # 6. 逐个字体嵌入
        for cfg in font_configs:
            font_name = cfg["name"]
            print(f"  嵌入字体: {font_name}")

            # 查找或创建 <w:font> 元素
            font_el, _ = _find_or_create_font_element(root, font_name)

            # 嵌入各字重
            weight_map = [
                ("regular", "embedRegular", "r:regular"),
                ("bold", "embedBold", "r:bold"),
                ("italic", "embedItalic", "r:italic"),
                ("bold_italic", "embedBoldItalic", "r:boldItalic"),
            ]

            for weight_key, embed_attr, _ in weight_map:
                font_file = cfg.get(weight_key)
                if not font_file or not os.path.exists(font_file):
                    continue

                # 读取字体数据（可选子集化）
                font_data = _read_font_bytes(font_file, subset=subset)

                # 生成 obfuscation GUID
                guid_str = str(uuid.uuid4()).upper()
                # 混淆字体数据
                obfuscated = obfuscate_font(font_data, guid_str)

                # 保存混淆后的字体文件
                font_filename = f"fnt{font_part_num}.odttf"
                font_filepath = os.path.join(embeddings_dir, font_filename)
                with open(font_filepath, "wb") as f:
                    f.write(obfuscated)
                font_part_num += 1

                # 添加 Content Type Override（每个字体 part 都需 Override，但同 PartName 不能重复）
                override_part_name = f"/word/embeddings/{font_filename}"
                existing_override = False
                for ov in ct_root.findall(f"{{{NS_CT}}}Override"):
                    if ov.get("PartName") == override_part_name:
                        existing_override = True
                        break
                if not existing_override:
                    override = ET.SubElement(ct_root, f"{{{NS_CT}}}Override")
                    override.set("PartName", override_part_name)
                    override.set("ContentType", FONT_CONTENT_TYPE)
                has_font_ct = True  # 后续 part 走同名查重逻辑即可

                # 添加 Relationship
                rid = f"rId{next_rid}"
                next_rid += 1
                rel = ET.SubElement(rels_root, f"{{{NS_PR}}}Relationship")
                rel.set("Id", rid)
                rel.set("Type", FONT_REL_TYPE)
                rel.set("Target", f"embeddings/{font_filename}")

                # 在 <w:font> 中添加 embed 属性
                embed_el = ET.SubElement(font_el, f"{{{NS_W}}}{embed_attr}")
                embed_el.set(f"{{{NS_R}}}id", rid)
                # 可选：设置 obfuscation（记录GUID，部分查看器用于反混淆）
                embed_el.set(f"{{{NS_W}}}obfuscated", guid_str.replace("-", "").upper())

            print(f"    ✅ {font_name} 已嵌入")

        # 7. 更新 fontTable.xml 的 count 属性
        font_count = len(root.findall(f"{{{NS_W}}}font"))
        root.set(f"{{{NS_W}}}count", str(font_count))

        # 8. 写回 XML 文件
        ET.ElementTree(root).write(font_table_path, xml_declaration=True, encoding="UTF-8")
        ET.ElementTree(rels_root).write(rels_path, xml_declaration=True, encoding="UTF-8")
        ET.ElementTree(ct_root).write(ct_path, xml_declaration=True, encoding="UTF-8")

        # 9. 重新打包 docx
        tmp_docx = docx_path + ".tmp"
        with zipfile.ZipFile(tmp_docx, "w", zipfile.ZIP_DEFLATED) as zf:
            for dirpath, dirnames, filenames in os.walk(work_dir):
                for filename in filenames:
                    filepath = os.path.join(dirpath, filename)
                    arcname = os.path.relpath(filepath, work_dir)
                    # 保持 [Content_Types].xml 在首位
                    zf.write(filepath, arcname)

        # 替换原文件
        shutil.move(tmp_docx, docx_path)

        size_mb = os.path.getsize(docx_path) / 1024 / 1024
        print(f"  ✅ 字体嵌入完成，docx体积: {size_mb:.2f} MB")
        return True

    except Exception as e:
        print(f"  ❌ 字体嵌入失败: {e}")
        import traceback
        traceback.print_exc()
        return False
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def get_default_font_configs(fonts_dir: str) -> List[Dict]:
    """获取默认字体配置（思源黑体+思源宋体）

    在 assets/fonts/ 目录下查找思源字体文件：
    - SourceHanSansSC-Regular.otf / SourceHanSansSC-Bold.otf
    - SourceHanSerifSC-Regular.otf / SourceHanSerifSC-Bold.otf
    也支持其他命名（NotoSansCJKsc 等）
    """
    configs = []

    # 思源黑体（Source Han Sans / Noto Sans CJK SC）
    sans_regular = _find_font(fonts_dir, [
        "SourceHanSansSC-Regular.otf", "SourceHanSansCN-Regular.otf",
        "NotoSansCJKsc-Regular.otf", "NotoSansSC-Regular.otf",
        "SourceHanSansSC-Regular.ttf",
    ])
    if sans_regular:
        sans_bold = _find_font(fonts_dir, [
            "SourceHanSansSC-Bold.otf", "SourceHanSansCN-Bold.otf",
            "NotoSansCJKsc-Bold.otf", "NotoSansSC-Bold.otf",
        ]) or sans_regular
        configs.append({
            "name": "思源黑体",
            "regular": sans_regular,
            "bold": sans_bold,
            "italic": sans_regular,  # 思源黑体无单独斜体，用Regular
            "bold_italic": sans_bold,
        })

    # 思源宋体（Source Han Serif / Noto Serif CJK SC）
    serif_regular = _find_font(fonts_dir, [
        "SourceHanSerifSC-Regular.otf", "SourceHanSerifCN-Regular.otf",
        "NotoSerifCJKsc-Regular.otf", "NotoSerifSC-Regular.otf",
    ])
    if serif_regular:
        serif_bold = _find_font(fonts_dir, [
            "SourceHanSerifSC-Bold.otf", "SourceHanSerifCN-Bold.otf",
            "NotoSerifCJKsc-Bold.otf", "NotoSerifSC-Bold.otf",
        ]) or serif_regular
        configs.append({
            "name": "思源宋体",
            "regular": serif_regular,
            "bold": serif_bold,
            "italic": serif_regular,
            "bold_italic": serif_bold,
        })

    return configs


def _find_font(fonts_dir: str, candidates: List[str]) -> Optional[str]:
    """在字体目录中查找候选字体文件"""
    for name in candidates:
        path = os.path.join(fonts_dir, name)
        if os.path.exists(path):
            return path
    return None


if __name__ == "__main__":
    # 自测：检查 obfuscation 算法
    print("字体嵌入模块自测：")
    test_guid = "A1B2C3D4-E5F6-7890-1234-567890ABCDEF"
    key = _guid_to_obfuscation_bytes(test_guid)
    print(f"  GUID: {test_guid}")
    print(f"  Obfuscation key (hex): {key.hex()}")
    print(f"  Key length: {len(key)} bytes")

    # 检查默认字体配置
    fonts_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets", "fonts")
    configs = get_default_font_configs(fonts_dir)
    if configs:
        print(f"\n  找到 {len(configs)} 个字体配置:")
        for c in configs:
            print(f"    {c['name']}: {os.path.basename(c['regular'])}")
    else:
        print(f"\n  ⚠️ 未在 {fonts_dir} 找到思源字体文件")
        print("  请下载思源黑体/宋体到此目录（见SKILL.md安装指引）")
