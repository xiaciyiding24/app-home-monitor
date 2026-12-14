# -*- coding: utf-8 -*-
"""
word_exporter.py - Word文档导出（python-docx）

汇总报告按固定板块顺序组织（见 TOP_LEVEL_SECTIONS），每个板块内部再按 APP /
数据源展开；单 APP 报告则用"采集元信息 / 推荐产品清单 / 轮播广告图 / 页面位置说明"
四段结构。板块数量请勿在本文件之外的文档里手写死——SKILL.md 的"N 大板块"由
scripts/selfcheck.py 反向对账 TOP_LEVEL_SECTIONS。

字体防错：所有run设置 w:rFonts 的 w:eastAsia + w:ascii 属性（防中文字体报错）。
导出后调用 font_embedder 嵌入思源字体到docx内部（任何机器打开不缺字体）。

图片格式兼容：python-docx 不支持 webp/avif 等现代格式，本模块自动检测并
转换为 PNG 后再插入 Word（转换在内存中完成，不产生临时文件）。
"""

import os
import io
import time
from datetime import datetime
from typing import List, Optional

from docx import Document
from docx.shared import Pt, Inches, Cm, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

# python-docx 支持的图片格式（通过 PIL 支持的格式）
# webp/avif 等现代格式需要先转换
DOCX_SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".tiff", ".tif"}

# 汇总报告的一级板块（编号即出现在 add_heading 标题里，自增板块时同步本表即可）。
# selfcheck.py 会校验每一项标题确实存在于本模块源码，因此 SECTION_COUNT 不是魔法数字。
TOP_LEVEL_SECTIONS = (
    "一、Banner 汇总清单",
    "二、页面模块汇总",
    "三、采集元信息",
    "四、多 APP / 多时点对比趋势",
    "五、自动点评意见",
    "六、媒体新闻监测",
    "七、舆论监控",
    "八、文字广告汇总",
    "九、视频广告监控",
    "十、跨源横向对比",
    "十一、竞品投放对比",
    "十二、源健康度与采集质量",
    "十三、舆情异动预警",
    "十四、广告位横向对比分析",
)
SECTION_COUNT = len(TOP_LEVEL_SECTIONS)


def _ensure_docx_compatible_image(image_path: str) -> str:
    """确保图片格式与 python-docx 兼容

    python-docx 只支持 jpg/png/gif/bmp/tiff 格式。
    webp/avif 等现代格式需要先用 Pillow 转换为 PNG。

    Args:
        image_path: 原始图片路径

    Returns:
        兼容的图片路径（原路径或转换后的路径）
        如果转换失败，返回 None
    """
    if not image_path or not os.path.exists(image_path):
        if image_path:
            print(f"    ⚠️ 图片文件不存在: {image_path}")
        return None

    # 检查文件大小
    file_size = os.path.getsize(image_path)
    if file_size < 100:
        print(f"    ⚠️ 图片文件太小({file_size}字节): {os.path.basename(image_path)}")
        return None

    # 检查扩展名
    ext = os.path.splitext(image_path)[1].lower()
    if ext in DOCX_SUPPORTED_IMAGE_EXTS:
        # 验证文件是否可读
        try:
            with open(image_path, 'rb') as f:
                header = f.read(8)
                # 检查常见图片格式的文件头
                if ext in ('.jpg', '.jpeg') and header[:2] != b'\xff\xd8':
                    print(f"    ⚠️ JPEG文件头不正确: {os.path.basename(image_path)}")
                elif ext == '.png' and header[:8] != b'\x89PNG\r\n\x1a\n':
                    print(f"    ⚠️ PNG文件头不正确: {os.path.basename(image_path)}")
        except Exception as e:
            print(f"    ⚠️ 读取图片文件失败: {e}")
        return image_path

    # 需要转换的格式（webp, avif, svg 等）
    print(f"    🔄 图片格式不兼容({ext})，尝试转换: {os.path.basename(image_path)}")
    try:
        from PIL import Image
        img = Image.open(image_path)

        print(f"      原始尺寸: {img.size}, 模式: {img.mode}")

        # 转换为 RGBA 模式（保留透明通道）或 RGB
        if img.mode in ('RGBA', 'LA', 'P'):
            # 创建白色背景
            background = Image.new('RGB', img.size, (255, 255, 255))
            if img.mode == 'P':
                img = img.convert('RGBA')
            background.paste(img, mask=img.split()[-1] if img.mode in ('RGBA', 'LA') else None)
            img = background
        elif img.mode != 'RGB':
            img = img.convert('RGB')

        # 保存为 PNG 到内存
        buffer = io.BytesIO()
        img.save(buffer, format='PNG', optimize=True)
        buffer.seek(0)

        # 写回原路径（替换扩展名）
        new_path = os.path.splitext(image_path)[0] + '.png'
        with open(new_path, 'wb') as f:
            f.write(buffer.getvalue())

        new_size = os.path.getsize(new_path)
        print(f"    ✅ 图片格式转换成功: {ext} → .png ({new_size//1024}KB)")
        return new_path

    except ImportError:
        print(f"    ❌ Pillow 未安装，无法转换 {ext} 格式图片")
        print(f"       请运行: pip install Pillow")
        return None
    except Exception as e:
        print(f"    ❌ 图片格式转换失败: {e}")
        return None


# 默认字体名（与 font_embedder 中配置的思源字体名一致）
# 若 assets/fonts/ 无思源字体文件，降级为 Windows 自带字体
EMBED_FONT_NAME = "思源黑体"
EMBED_FONT_NAME_SERIF = "思源宋体"
FALLBACK_FONT_NAME = "微软雅黑"  # Windows自带，无思源字体时降级


def set_run_font(run, font_name: str, size: Optional[float] = None, bold: bool = False,
                 color: Optional[RGBColor] = None):
    """设置run的字体（防导出报错的关键：设置 w:eastAsia 属性）

    python-docx 默认只设 w:ascii，中文字符会因缺少 w:eastAsia 而报错或乱码。
    本函数同时设置 w:eastAsia + w:ascii + w:hAnsi，彻底解决中文字体问题。
    """
    run.font.name = font_name
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), font_name)
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)
    rFonts.set(qn("w:cs"), font_name)
    if size is not None:
        run.font.size = Pt(size)
    if bold:
        run.font.bold = True
    if color is not None:
        run.font.color.rgb = color


def add_heading(doc, text: str, level: int, font_name: str):
    """添加标题（自定义字体）"""
    heading = doc.add_heading(level=level)
    run = heading.add_run(text)
    sizes = {0: 22, 1: 16, 2: 14, 3: 12, 4: 11}
    set_run_font(run, font_name, size=sizes.get(level, 11), bold=True,
                 color=RGBColor(0x1F, 0x49, 0x7D) if level <= 1 else None)
    return heading


def add_paragraph(doc, text: str, font_name: str, size: float = 10.5,
                  bold: bool = False, color: Optional[RGBColor] = None,
                  alignment=None):
    """添加段落（自定义字体）"""
    p = doc.add_paragraph()
    if alignment is not None:
        p.alignment = alignment
    run = p.add_run(text)
    set_run_font(run, font_name, size=size, bold=bold, color=color)
    return p


def set_cell_font(cell, text: str, font_name: str, size: float = 10, bold: bool = False):
    """设置表格单元格字体

    性能说明：原实现先 cell.text = "" 会销毁默认段落并新建，151 APP × 5 表 × N 单元格
    时累计浪费可观。改为直接对默认段落 add_run，省掉一次段落重建。
    """
    p = cell.paragraphs[0]
    # 清空既有 runs（避免 append 堆积），但保留默认段落
    for r in list(p.runs):
        r._element.getparent().remove(r._element)
    run = p.add_run(text)
    set_run_font(run, font_name, size=size, bold=bold)


def _get_ad_slogan(frame) -> str:
    """从轮播帧获取广告语（优先视觉校验结果，其次OCR）"""
    if frame.vision_result and frame.vision_result.get("verified"):
        slogan = frame.vision_result.get("ad_slogan", "")
        if slogan:
            return slogan
    return frame.ocr_text or "（未提取到广告语）"


def _get_product_info_from_vision(frame) -> dict:
    """从视觉校验结果获取产品信息"""
    if frame.vision_result and frame.vision_result.get("verified"):
        return {
            "product_name": frame.vision_result.get("product_name", ""),
            "product_type": frame.vision_result.get("product_type", ""),
            "call_to_action": frame.vision_result.get("call_to_action", ""),
            "description": frame.vision_result.get("description", ""),
        }
    return {}


def add_meta_info(doc, result, font_name: str):
    """添加采集元信息"""
    add_heading(doc, "一、采集元信息", level=2, font_name=font_name)

    meta_data = [
        ("APP名称", f"{result.app_name}（{result.category}）"),
        ("数据来源URL", result.url),
        ("采集时间", result.timestamp),
        ("可爬性评级", {"full": "✅ 完全可爬", "partial": "🟡 部分可爬", "none": "❌ 不可爬"}.get(result.scrapable, result.scrapable)),
        ("爬取状态", "✅ 成功" if result.success else f"❌ 失败: {result.error or '未知'}"),
    ]
    # v10.3: 行数与数据源自动同步（此前硬编码 rows=5，加行漏改会越界崩溃）
    meta_table = doc.add_table(rows=len(meta_data), cols=2)
    meta_table.style = "Light Grid Accent 1"
    meta_table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, (k, v) in enumerate(meta_data):
        set_cell_font(meta_table.cell(i, 0), k, font_name, size=10, bold=True)
        set_cell_font(meta_table.cell(i, 1), v, font_name, size=10)

    doc.add_paragraph()

    # 首页截图
    if result.screenshot_path and os.path.exists(result.screenshot_path):
        add_heading(doc, "首页全页截图", level=3, font_name=font_name)
        try:
            # 确保图片格式兼容 python-docx
            compatible_path = _ensure_docx_compatible_image(result.screenshot_path)
            if compatible_path:
                doc.add_picture(compatible_path, width=Inches(5.5))
                last_paragraph = doc.paragraphs[-1]
                last_paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                add_paragraph(doc, "（截图格式不兼容，已跳过）", font_name, size=9, color=RGBColor(0xCC, 0x00, 0x00))
        except Exception as e:
            add_paragraph(doc, f"（截图插入失败: {e}）", font_name, size=9, color=RGBColor(0xCC, 0x00, 0x00))


def add_product_list(doc, result, font_name: str):
    """添加推荐产品清单"""
    add_heading(doc, "二、首页推荐产品清单", level=2, font_name=font_name)

    if not result.products:
        add_paragraph(doc, "（未提取到推荐产品，可能页面结构需调试或内容需登录）", font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
        return

    add_paragraph(doc, f"共发现 {len(result.products)} 个推荐产品：", font_name, size=10)

    # 产品表格
    table = doc.add_table(rows=len(result.products) + 1, cols=5)
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    # 表头
    headers = ["序号", "产品名称", "类型", "页面位置", "详情链接"]
    for i, h in enumerate(headers):
        set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)

    # 数据行
    for idx, product in enumerate(result.products):
        row = idx + 1
        set_cell_font(table.cell(row, 0), str(row), font_name, size=9)
        set_cell_font(table.cell(row, 1), product.name, font_name, size=9)
        set_cell_font(table.cell(row, 2), product.product_type, font_name, size=9)
        set_cell_font(table.cell(row, 3), product.page_position, font_name, size=9)
        # BUG FIX(v7.5-16): 原写法 `product.detail_url[:40] + "..." if len(...) > 40
        # else (product.detail_url or "—")` 三元优先级错 —— `or "—"` 只兜住了 else 分支，
        # len() 仍先对原值求值。DB 回读路径（storage.py 的 detail_url TEXT 可为 NULL）
        # 拿到 None 时直接 TypeError，整张产品表渲染崩掉。
        url = product.detail_url or "—"
        link_text = url[:40] + "..." if len(url) > 40 else url
        set_cell_font(table.cell(row, 4), link_text, font_name, size=8)


def add_carousel_frames(doc, result, font_name: str):
    """添加轮播广告图每帧"""
    add_heading(doc, "三、轮播广告图（逐帧）", level=2, font_name=font_name)

    if not result.carousel_frames:
        add_paragraph(doc, "（未检测到轮播广告图组件，或该APP首页无轮播广告）", font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
        return

    add_paragraph(doc, f"共捕获 {len(result.carousel_frames)} 帧轮播广告图：", font_name, size=10)

    for frame in result.carousel_frames:
        add_heading(doc, f"第 {frame.frame_index} 帧", level=3, font_name=font_name)

        # 广告图片
        if frame.image_path and os.path.exists(frame.image_path):
            try:
                # 确保图片格式兼容 python-docx（webp 等需要转换）
                compatible_path = _ensure_docx_compatible_image(frame.image_path)
                if compatible_path:
                    doc.add_picture(compatible_path, width=Inches(5.0))
                    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
                else:
                    add_paragraph(doc, "（图片格式不兼容，已跳过）", font_name, size=9, color=RGBColor(0xCC, 0x00, 0x00))
            except Exception as e:
                add_paragraph(doc, f"（图片插入失败: {e}）", font_name, size=9, color=RGBColor(0xCC, 0x00, 0x00))
        elif frame.image_url:
            add_paragraph(doc, f"图片URL: {frame.image_url}（下载失败）", font_name, size=9, color=RGBColor(0xCC, 0x00, 0x00))

        # 广告语信息表
        slogan = _get_ad_slogan(frame)
        vision_info = _get_product_info_from_vision(frame)

        info_table = doc.add_table(rows=5, cols=2)
        info_table.style = "Light List Accent 1"
        info_data = [
            ("广告语", slogan),
            ("推荐产品", vision_info.get("product_name", "—")),
            ("产品类型", vision_info.get("product_type", "—")),
            ("页面位置", frame.page_position),
            ("跳转链接", frame.link_url or "—"),
        ]
        for i, (k, v) in enumerate(info_data):
            set_cell_font(info_table.cell(i, 0), k, font_name, size=9, bold=True)
            set_cell_font(info_table.cell(i, 1), v, font_name, size=9)

        # OCR/视觉校验状态
        status_parts = []
        if frame.ocr_text:
            status_parts.append(f"OCR置信度 {frame.ocr_confidence}")
        if frame.vision_result:
            if frame.vision_result.get("verified"):
                status_parts.append("视觉模型已校验")
            elif frame.vision_result.get("error"):
                status_parts.append(f"视觉校验: {frame.vision_result['error'][:30]}")
        if status_parts:
            add_paragraph(doc, f"提取方式: {' | '.join(status_parts)}", font_name, size=8, color=RGBColor(0x99, 0x99, 0x99))

        doc.add_paragraph()


def add_page_positions(doc, result, font_name: str):
    """添加页面位置说明"""
    add_heading(doc, "四、页面位置说明", level=2, font_name=font_name)

    if result.page_positions:
        for pos in result.page_positions:
            add_paragraph(doc, f"• {pos}", font_name, size=10)
    else:
        add_paragraph(doc, "（未提取到页面位置信息）", font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))

    # 备注
    if result.notes:
        add_paragraph(doc, "", font_name, size=8)
        add_paragraph(doc, f"备注: {result.notes}", font_name, size=9, color=RGBColor(0x66, 0x66, 0x66))


def add_manual_hint_section(doc, result, font_name: str):
    """不可爬APP的手动补充指引（蚂蚁财富）"""
    add_heading(doc, "手动补充指引", level=2, font_name=font_name)
    add_paragraph(doc, "该APP无公开Web首页，无法自动爬取。请按以下步骤手动补充：",
                  font_name, size=10, color=RGBColor(0xCC, 0x66, 0x00))

    # 从app_registry获取manual_hint
    try:
        from app_registry import get_app
        app = get_app(result.app_key)
        if app.manual_hint:
            for line in app.manual_hint.split("；"):
                line = line.strip()
                if line:
                    add_paragraph(doc, f"• {line}", font_name, size=10)
    except Exception:
        pass


# ============================================================
# 板块 1：Banner 汇总清单（跨 APP 缩略图 + 链接 + 文案）
# ============================================================
def add_banner_summary(doc, results, font_name: str):
    """板块 1：Banner 汇总清单（跨 APP）

    表格列：APP / 帧号 / 缩略图 / 广告语 / 跳转链接
    """
    add_heading(doc, "一、Banner 汇总清单（跨 APP）", level=1, font_name=font_name)
    add_paragraph(doc, "本表汇总本次采集到的所有轮播广告帧；点击缩略图可放大查看原图。",
                  font_name, size=10, color=RGBColor(0x66, 0x66, 0x66))

    # 统计总帧数
    total_frames = sum(len(r.carousel_frames) for r in results)
    add_paragraph(doc, f"共 {total_frames} 帧（来自 {len([r for r in results if r.carousel_frames])} 家 APP）：",
                  font_name, size=10)

    if total_frames == 0:
        add_paragraph(doc, "（本次未采集到任何轮播帧）", font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
        return

    table = doc.add_table(rows=1, cols=5)
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    headers = ["APP", "帧号", "缩略图", "广告语", "跳转链接"]
    for i, h in enumerate(headers):
        set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)

    for r in results:
        for f in r.carousel_frames:
            row = table.add_row().cells
            set_cell_font(row[0], r.app_name, font_name, size=9)
            set_cell_font(row[1], str(f.frame_index), font_name, size=9)
            # 缩略图
            if f.image_path and os.path.exists(f.image_path):
                try:
                    # 确保图片格式兼容 python-docx（webp 等需要转换）
                    compatible_path = _ensure_docx_compatible_image(f.image_path)
                    if compatible_path:
                        para = row[2].paragraphs[0]
                        para.add_run().add_picture(compatible_path, width=Cm(3.0))
                    else:
                        set_cell_font(row[2], "—", font_name, size=9)
                except Exception as e:
                    set_cell_font(row[2], f"（缩略图失败: {str(e)[:30]}）", font_name, size=8, color=RGBColor(0xCC, 0x00, 0x00))
            else:
                set_cell_font(row[2], "—", font_name, size=9)
            slogan = _get_ad_slogan(f)
            set_cell_font(row[3], (slogan or "—")[:80], font_name, size=9)
            set_cell_font(row[4], (f.link_url or "—")[:60], font_name, size=8)


# ============================================================
# 板块 2：页面模块（导航 / 卡片 / 活动入口）
# ============================================================
def add_page_module_summary(doc, results, font_name: str):
    """板块 2：页面模块（跨 APP）

    表格列：APP / 类型 / 文本 / 链接
    """
    add_heading(doc, "二、页面模块汇总（导航 / 卡片 / 活动入口）", level=1, font_name=font_name)
    add_paragraph(doc, "本表汇总本次采集到的非登录展示信息：顶部导航、产品卡片、活动入口、tab 频道。",
                  font_name, size=10, color=RGBColor(0x66, 0x66, 0x66))

    has_any = any(getattr(r, "page_modules", None) for r in results)
    if not has_any:
        add_paragraph(doc, "（本次未抽取到页面模块数据 — 需要再跑一次 enable modules 的版本）",
                      font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
        return

    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    headers = ["APP", "类型", "文本", "链接"]
    for i, h in enumerate(headers):
        set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)

    type_zh = {"nav": "导航", "tab": "Tab", "card": "卡片", "entry": "活动入口"}
    for r in results:
        modules = getattr(r, "page_modules", None) or []
        for m in modules:
            row = table.add_row().cells
            set_cell_font(row[0], r.app_name, font_name, size=9)
            set_cell_font(row[1], type_zh.get(m.kind, m.kind), font_name, size=9)
            set_cell_font(row[2], (m.label or "—")[:50], font_name, size=9)
            set_cell_font(row[3], (m.link_url or "—")[:60], font_name, size=8)


# ============================================================
# 板块 3：元数据 + 整页截图（已有，包装为独立大节）
# ============================================================
def add_global_meta(doc, results, font_name: str):
    """板块 3：全局元信息 + 整页截图（每家一张）"""
    add_heading(doc, "三、采集元信息（全局）", level=1, font_name=font_name)

    success_count = sum(1 for r in results if r.success)
    partial_count = sum(1 for r in results if r.scrapable == "partial")
    none_count = sum(1 for r in results if r.scrapable == "none")
    total_products = sum(len(r.products) for r in results)
    total_frames = sum(len(r.carousel_frames) for r in results)
    total_modules = sum(len(getattr(r, "page_modules", []) or []) for r in results)

    meta_table = doc.add_table(rows=8, cols=2)
    meta_table.style = "Light Grid Accent 1"
    meta_data = [
        ("采集时间", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ("APP 总数", f"{len(results)} 家"),
        ("成功爬取", f"{success_count} 家"),
        ("部分可爬", f"{partial_count} 家"),
        ("不可爬（手动指引）", f"{none_count} 家"),
        ("推荐产品总数", f"{total_products} 个"),
        ("轮播广告帧总数", f"{total_frames} 帧"),
        ("页面模块总数", f"{total_modules} 项"),
    ]
    for i, (k, v) in enumerate(meta_data):
        set_cell_font(meta_table.cell(i, 0), k, font_name, size=10, bold=True)
        set_cell_font(meta_table.cell(i, 1), v, font_name, size=10)

    doc.add_paragraph()

    # v7.4 BUG FIX: 整页截图已在每家 APP 章节的『一、采集元信息』里嵌入，板块 3 这里不再重复嵌图。
    # 改为文字概览 + 跳转链接，文件大小可减少 30-50%（首页截图通常 200-500KB/张 × 137 家）。
    add_heading(doc, "首页截图文件清单", level=2, font_name=font_name)
    add_paragraph(doc, "（每家 APP 的首页截图已在下方『按 APP 分章节』的『一、采集元信息』中嵌入展示，此处仅列文件路径。）",
                  font_name, size=9, color=RGBColor(0x66, 0x66, 0x66))
    screenshot_table = doc.add_table(rows=1, cols=3)
    screenshot_table.style = "Light List Accent 1"
    for i, h in enumerate(["APP", "文件大小(KB)", "路径"]):
        set_cell_font(screenshot_table.cell(0, i), h, font_name, size=10, bold=True)
    for r in results:
        if r.screenshot_path and os.path.exists(r.screenshot_path):
            row = screenshot_table.add_row().cells
            set_cell_font(row[0], r.app_name, font_name, size=9)
            set_cell_font(row[1], f"{os.path.getsize(r.screenshot_path) // 1024}", font_name, size=9)
            set_cell_font(row[2], r.screenshot_path, font_name, size=8)


# ============================================================
# 板块 5：自动点评（统计型 + 趋势型 + 可选 LLM）
# ============================================================
def add_commentary_section(doc, commentary: dict, font_name: str):
    """板块 5：自动点评（来自 commentary_engine）

    Args:
        commentary: generate_full_commentary 返回的 dict
        font_name: 字体名

    展示：
        - 人话要点（4-8 条）
        - 推广热点分布（横向对比）
        - 产品类型分布
        - 趋势变化要点（若有 diff）
        - LLM 整页点评（若有且启用）
    """
    add_heading(doc, "五、自动点评意见", level=1, font_name=font_name)
    add_paragraph(doc, "本板块由 commentary_engine 自动生成，包含统计型、趋势型、"
                       "可选 LLM 三类点评。LLM 点评需配置 VISION_API_KEY 且指定 "
                       "--with-llm-comment 参数才会启用。",
                  font_name, size=10, color=RGBColor(0x66, 0x66, 0x66))

    stat = commentary.get("statistical") or {}
    trend = commentary.get("trend") or {}
    llm_per_app = commentary.get("llm") or {}

    # 5.1 人话要点（合并统计型 + 趋势型）
    add_heading(doc, "5.1 人话要点", level=2, font_name=font_name)
    highlights = commentary.get("highlights") or []
    if not highlights:
        add_paragraph(doc, "（本次无点评数据）",
                      font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
    else:
        for h in highlights:
            add_paragraph(doc, f"• {h}", font_name, size=10.5)

    # 5.2 推广热点分布
    add_heading(doc, "5.2 推广热点分布", level=2, font_name=font_name)
    hotsales = stat.get("hotsales_distribution") or {}
    if not hotsales:
        add_paragraph(doc, "（本次未识别到推广热点关键词）",
                      font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
    else:
        # 按 count 排序
        sorted_hots = sorted(hotsales.items(), key=lambda x: x[1], reverse=True)
        total_hits = sum(cnt for _, cnt in sorted_hots) or 1
        table = doc.add_table(rows=len(sorted_hots) + 1, cols=3)
        table.style = "Light Grid Accent 1"
        for i, h in enumerate(["推广主题", "命中次数", "占比"]):
            set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)
        for r_idx, (theme, cnt) in enumerate(sorted_hots, start=1):
            pct = round(cnt * 100 / total_hits, 1)
            set_cell_font(table.cell(r_idx, 0), theme, font_name, size=10)
            set_cell_font(table.cell(r_idx, 1), str(cnt), font_name, size=10)
            set_cell_font(table.cell(r_idx, 2), f"{pct}%", font_name, size=10)

    # 5.3 推荐产品类型分布
    add_heading(doc, "5.3 推荐产品类型分布", level=2, font_name=font_name)
    prod_types = stat.get("product_type_distribution") or {}
    if not prod_types:
        add_paragraph(doc, "（本次未识别到推荐产品类型）",
                      font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
    else:
        sorted_types = sorted(prod_types.items(), key=lambda x: x[1], reverse=True)
        total_p = sum(cnt for _, cnt in sorted_types) or 1
        table = doc.add_table(rows=len(sorted_types) + 1, cols=3)
        table.style = "Light Grid Accent 1"
        for i, h in enumerate(["产品类型", "产品数", "占比"]):
            set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)
        for r_idx, (ptype, cnt) in enumerate(sorted_types, start=1):
            pct = round(cnt * 100 / total_p, 1)
            set_cell_font(table.cell(r_idx, 0), ptype, font_name, size=10)
            set_cell_font(table.cell(r_idx, 1), str(cnt), font_name, size=10)
            set_cell_font(table.cell(r_idx, 2), f"{pct}%", font_name, size=10)

    # 5.4 同类别横向对比（最有 insight 的部分）
    add_heading(doc, "5.4 同类别横向对比", level=2, font_name=font_name)
    cat_comp = stat.get("category_comparison") or {}
    # 只展示有数据的类别（>=2 个 APP）
    valid_cats = [
        cat for cat, themes in cat_comp.items()
        if sum(themes.values()) >= 1
    ]
    if len(valid_cats) < 2:
        add_paragraph(doc, "（本次采集到的同类 APP 不足 2 个，无法横向对比）",
                      font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
    else:
        add_paragraph(doc, f"下表对比 {len(valid_cats)} 个类别各自的推广热点分布（命中次数）：",
                      font_name, size=10)
        # 取所有出现的主题作为列
        all_themes = sorted({t for themes in cat_comp.values() for t in themes.keys()})
        table = doc.add_table(rows=len(valid_cats) + 1, cols=len(all_themes) + 1)
        table.style = "Light Grid Accent 1"
        set_cell_font(table.cell(0, 0), "类别", font_name, size=9, bold=True)
        for i, theme in enumerate(all_themes):
            set_cell_font(table.cell(0, i + 1), theme, font_name, size=9, bold=True)
        for r_idx, cat in enumerate(valid_cats, start=1):
            set_cell_font(table.cell(r_idx, 0), cat, font_name, size=9)
            for c_idx, theme in enumerate(all_themes):
                cnt = cat_comp.get(cat, {}).get(theme, 0)
                set_cell_font(table.cell(r_idx, c_idx + 1),
                              str(cnt) if cnt > 0 else "—",
                              font_name, size=9)

    # 5.5 趋势型点评（若有 diff）
    add_heading(doc, "5.5 趋势型点评", level=2, font_name=font_name)
    if not trend or trend.get("total_changes", 0) == 0:
        add_paragraph(doc, "（首次采集或无 diff 数据，暂无趋势点评；"
                           "用 --collect 模式跑第 2 次即可生成）",
                      font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
    else:
        for h in trend.get("highlights", []):
            add_paragraph(doc, f"• {h}", font_name, size=10.5)

    # 5.6 LLM 整页点评（若有且启用）
    add_heading(doc, "5.6 LLM 整页点评", level=2, font_name=font_name)
    if not llm_per_app:
        add_paragraph(doc, "（LLM 点评未启用；启动时加 --with-llm-comment "
                           "且配置 VISION_API_KEY 环境变量即可启用）",
                      font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
    else:
        for app_key, lines in llm_per_app.items():
            add_paragraph(doc, f"【{app_key}】", font_name, size=10, bold=True)
            for line in lines:
                add_paragraph(doc, f"  {line}", font_name, size=10)


# ============================================================
# 板块 6：媒体新闻监测（v8 新增）
# ============================================================
def add_news_section(doc, results, font_name: str):
    """板块 6：跨源媒体新闻表格 + 各机构报道量排行"""
    add_heading(doc, "六、媒体新闻监测", level=1, font_name=font_name)

    news_all = []
    for r in results:
        for n in getattr(r, "news", []) or []:
            news_all.append((r, n))
    if not news_all:
        add_paragraph(doc, "（本次未采集到媒体新闻数据）", font_name, size=10,
                      color=RGBColor(0x99, 0x99, 0x99))
        return

    add_paragraph(doc, f"共 {len(news_all)} 篇新闻：", font_name, size=10)
    table = doc.add_table(rows=1, cols=5)
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(["机构/来源", "新闻标题", "发布时间", "作者", "链接"]):
        set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)
    for r, n in news_all[:100]:
        row = table.add_row().cells
        set_cell_font(row[0], f"{getattr(n, 'source_name', '') or r.app_name}", font_name, size=9)
        set_cell_font(row[1], (n.title or "—")[:50], font_name, size=9)
        set_cell_font(row[2], (n.publish_time or "—"), font_name, size=9)
        set_cell_font(row[3], (n.author or "—"), font_name, size=8)
        set_cell_font(row[4], (n.url or "—")[:40], font_name, size=8)

    # 报道量排行
    from collections import Counter
    report_count = Counter((getattr(n, "source_name", "") or r.app_name) for r, n in news_all)
    add_paragraph(doc, "", font_name, size=6)
    add_heading(doc, "报道量排行", level=2, font_name=font_name)
    for name, cnt in report_count.most_common(10):
        add_paragraph(doc, f"  • {name}：{cnt} 篇", font_name, size=10)


# ============================================================
# 板块 7：舆论监控（论坛/自媒体）(v8 新增)
# ============================================================
def add_opinion_section(doc, results, font_name: str, commentary=None):
    """板块 7：舆论监控 —— 情感分布 + 舆情热点 + 热帖榜"""
    add_heading(doc, "七、舆论监控（论坛 / 自媒体）", level=1, font_name=font_name)

    posts_all = []
    for r in results:
        for p in getattr(r, "posts", []) or []:
            posts_all.append((r, p))
    if not posts_all:
        add_paragraph(doc, "（本次无论坛/帖子数据）", font_name, size=10,
                      color=RGBColor(0x99, 0x99, 0x99))
        return

    add_paragraph(doc, f"共 {len(posts_all)} 条帖子/讨论：", font_name, size=10)

    # 舆情热点（优先用点评引擎结果）
    opinion = (commentary or {}).get("opinion", {})
    hot_topics = opinion.get("hot_topics", {})
    if hot_topics:
        add_heading(doc, "舆情热点 TOP", level=2, font_name=font_name)
        for theme, cnt in sorted(hot_topics.items(), key=lambda x: x[1], reverse=True)[:10]:
            add_paragraph(doc, f"  • {theme}：{cnt} 次", font_name, size=10)

    # 热帖榜
    hot_posts = opinion.get("hot_posts", [])
    if hot_posts:
        add_heading(doc, "热帖榜", level=2, font_name=font_name)
        table = doc.add_table(rows=1, cols=5)
        table.style = "Light Grid Accent 1"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        for i, h in enumerate(["帖子标题", "回复", "浏览", "点赞", "来源"]):
            set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)
        for hp in hot_posts[:20]:
            row = table.add_row().cells
            set_cell_font(row[0], (hp.get("title", "") or "—")[:40], font_name, size=9)
            set_cell_font(row[1], str(hp.get("reply", 0)), font_name, size=9)
            set_cell_font(row[2], str(hp.get("view", 0)), font_name, size=9)
            set_cell_font(row[3], str(hp.get("like", 0)), font_name, size=9)
            set_cell_font(row[4], "论坛", font_name, size=8)


# ============================================================
# 板块 8：文字广告汇总（v8 新增）
# ============================================================
def add_text_ad_section(doc, results, font_name: str):
    """板块 8：跨源文字广告汇总"""
    add_heading(doc, "八、文字广告汇总", level=1, font_name=font_name)

    ads_all = []
    for r in results:
        for t in getattr(r, "text_ads", []) or []:
            ads_all.append((r, t))
    if not ads_all:
        add_paragraph(doc, "（本次未采集到文字广告）", font_name, size=10,
                      color=RGBColor(0x99, 0x99, 0x99))
        return

    add_paragraph(doc, f"共 {len(ads_all)} 条文字广告：", font_name, size=10)
    table = doc.add_table(rows=1, cols=4)
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(["机构/来源", "广告文案", "位置", "链接"]):
        set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)
    for r, t in ads_all[:100]:
        row = table.add_row().cells
        set_cell_font(row[0], r.app_name or r.app_key, font_name, size=9)
        set_cell_font(row[1], (t.ad_text or "—")[:60], font_name, size=9)
        set_cell_font(row[2], (t.page_position or "—"), font_name, size=8)
        set_cell_font(row[3], (t.link_url or "—")[:40], font_name, size=8)


# ============================================================
# 板块 9：视频广告（v8 阶段2）
# ============================================================
def add_video_section(doc, results, font_name: str):
    """板块 9：视频广告汇总（阶段2）"""
    add_heading(doc, "九、视频广告监控", level=1, font_name=font_name)

    videos_all = []
    for r in results:
        for v in getattr(r, "videos", []) or []:
            videos_all.append((r, v))
    if not videos_all:
        add_paragraph(doc, "（本次未采集到视频广告）", font_name, size=10,
                      color=RGBColor(0x99, 0x99, 0x99))
        return

    add_paragraph(doc, f"共 {len(videos_all)} 条视频广告：", font_name, size=10)
    table = doc.add_table(rows=1, cols=5)
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(["机构/来源", "视频标题", "时长(s)", "海报", "字幕/OCR摘要"]):
        set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)
    for r, v in videos_all[:50]:
        row = table.add_row().cells
        set_cell_font(row[0], r.app_name or r.app_key, font_name, size=9)
        set_cell_font(row[1], (v.title or "—")[:40], font_name, size=9)
        # v10.3 修复: duration_sec 可能为 None（DB NULL 回读构造的对象），
        # f"{None:.0f}" 会抛 TypeError 使整个 Word 生成失败
        set_cell_font(row[2], f"{(v.duration_sec or 0):.0f}", font_name, size=9)
        if v.poster_path and os.path.exists(v.poster_path):
            try:
                # 确保图片格式兼容 python-docx（webp 等需要转换）
                compatible_path = _ensure_docx_compatible_image(v.poster_path)
                if compatible_path:
                    para = row[3].paragraphs[0]
                    para.add_run().add_picture(compatible_path, width=Cm(2.5))
                else:
                    set_cell_font(row[3], "—", font_name, size=8)
            except Exception:
                set_cell_font(row[3], "—", font_name, size=8)
        else:
            set_cell_font(row[3], "—", font_name, size=8)
        set_cell_font(row[4], (v.transcript or v.ocr_combined or "—")[:60], font_name, size=8)


# ============================================================
# 板块 10：跨源横向对比（v8 新增）
# ============================================================
def add_cross_source_section(doc, results, font_name: str, commentary=None):
    """板块 10：跨源横向对比 —— 机构×平台矩阵"""
    add_heading(doc, "十、跨源横向对比（多机构 × 多平台）", level=1, font_name=font_name)

    cross = (commentary or {}).get("cross_source", {})
    company_ads = cross.get("company_ads", {})
    if not company_ads:
        add_paragraph(doc, "（本次无多源对比数据）", font_name, size=10,
                      color=RGBColor(0x99, 0x99, 0x99))
        return

    # 机构 × 投放量矩阵
    add_paragraph(doc, "各机构广告投放量（轮播帧 + 文字广告 + 视频，代理口径）：", font_name, size=10)
    table = doc.add_table(rows=1, cols=3)
    table.style = "Light Grid Accent 1"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for i, h in enumerate(["机构", "广告投放量", "新闻曝光量"]):
        set_cell_font(table.cell(0, i), h, font_name, size=10, bold=True)
    company_news = cross.get("company_news", {})
    all_orgs = set(company_ads) | set(company_news)
    for org in sorted(all_orgs, key=lambda x: company_ads.get(x, 0), reverse=True)[:30]:
        row = table.add_row().cells
        set_cell_font(row[0], org, font_name, size=9)
        set_cell_font(row[1], str(company_ads.get(org, 0)), font_name, size=9)
        set_cell_font(row[2], str(company_news.get(org, 0)), font_name, size=9)

    # 平台维度
    platform = cross.get("platform_activity", {})
    if platform:
        add_heading(doc, "平台活跃度", level=2, font_name=font_name)
        platform_cn = {"app": "APP首页", "website": "机构官网", "media": "财经媒体",
                       "forum": "财经论坛", "social": "自媒体"}
        for src, cnt in sorted(platform.items(), key=lambda x: x[1], reverse=True):
            add_paragraph(doc, f"  • {platform_cn.get(src, src)}：{cnt} 条", font_name, size=10)


# ============================================================
# 板块 4：多 APP / 多时点对比趋势（含表格 + 折线图）
# ============================================================
def add_trend_section(doc, diffs, font_name: str, storage=None, runs=None):
    """板块 4：对比趋势（多 APP / 多时点）

    Args:
        doc: Document
        diffs: list[DiffItem]（来自 diff_engine.diff_runs 或 diff_recent）
        font_name: 字体名
        storage: RunStorage（可选，用于列出最近 N 次 run 统计）
        runs: list[RunRecord]（可选，最近 N 次 run 列表）
    """
    add_heading(doc, "四、多 APP / 多时点对比趋势", level=1, font_name=font_name)
    add_paragraph(doc, "本板块展示本次采集相对基线的差异（含 banner 文案变化、新增/消失的帧与产品）。",
                  font_name, size=10, color=RGBColor(0x66, 0x66, 0x66))

    # 4.1 文字摘要
    from diff_engine import summarize_diffs, render_trend_text, CHANGE_TYPE_CN
    summary = summarize_diffs(diffs)
    # v7.5：中文名从 diff_engine.CHANGE_TYPE_CN 单一真源取，不再本地复制一份
    type_names = CHANGE_TYPE_CN
    add_heading(doc, "4.1 变化摘要", level=2, font_name=font_name)
    if not diffs:
        add_paragraph(doc, "（暂无对比基线 — 首次采集或 diff 为空）",
                      font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
    else:
        add_paragraph(doc, render_trend_text(diffs), font_name, size=10)
        for ct, n in summary.items():
            add_paragraph(doc, f"  • {type_names.get(ct, ct)}：{n} 项", font_name, size=10)

    # 4.2 详细 diff 列表
    add_heading(doc, "4.2 详细变化列表", level=2, font_name=font_name)
    if not diffs:
        add_paragraph(doc, "（无）", font_name, size=10, color=RGBColor(0x99, 0x99, 0x99))
    else:
        for d in diffs:
            line = f"【{type_names.get(d.change_type, d.change_type)}】{d.app_name}：{d.detail}"
            add_paragraph(doc, line, font_name, size=9.5)

    # 4.3 折线图（matplotlib 嵌入思源字体）
    if storage and runs and len(runs) >= 2:
        add_heading(doc, "4.3 趋势图（轮播帧数随时间变化）", level=2, font_name=font_name)
        _add_trend_chart(doc, storage, runs, font_name)


# 模块级缓存：matplotlib 字体注册一次即可，避免每张图重 IO + 重建 fontmanager
_MPL_FONTS_REGISTERED = False


def _register_mpl_chinese_fonts() -> list:
    """注册思源字体到 matplotlib 并返回 fc 列表；失败回退 Windows 字体。

    Returns:
        注册成功时返回已加载的字体文件名（用于诊断），失败返回空列表。
    """
    global _MPL_FONTS_REGISTERED
    try:
        import matplotlib
        matplotlib.use("Agg")
        from matplotlib import font_manager
        import matplotlib.pyplot as plt
    except ImportError:
        return []

    if _MPL_FONTS_REGISTERED:
        return []

    try:
        from font_embedder import get_default_font_configs
        from pathlib import Path
        fonts_dir = str(Path(__file__).resolve().parent.parent / "assets" / "fonts")
        fc = get_default_font_configs(fonts_dir)

        registered = []
        for fcfg in fc:
            # BUG FIX: 字体配置 dict 的键是 "regular"/"bold"/"italic"/"bold_italic"，
            # 旧代码误用 "path"，导致 fpath 永远为 None → addfont 从不调用 → 中文渲染成豆腐框
            for weight_key in ("regular", "bold", "italic", "bold_italic"):
                font_file = fcfg.get(weight_key)
                if font_file and os.path.exists(font_file):
                    try:
                        font_manager.fontManager.addfont(font_file)
                        registered.append(os.path.basename(font_file))
                    except Exception:
                        pass

        # 加完字体后，再用实际 family name 配 rcParams（Source Han Sans SC / Noto Sans CJK SC）
        plt.rcParams["font.sans-serif"] = [
            "Source Han Sans SC",
            "Noto Sans CJK SC",
            "思源黑体",
            "Microsoft YaHei",
            "SimHei",
            "DejaVu Sans",
        ]
        plt.rcParams["axes.unicode_minus"] = False
        _MPL_FONTS_REGISTERED = True
        return registered
    except Exception:
        return []


def _add_competitor_section(doc, competitor_report, font_name: str):
    """v10: 竞品对比板块（强度 TOP10 柱状图 + 品类/平台矩阵 + 相似对 + 素材复用）。

    消费 competitor_comparator.full_competitor_report() 输出。
    空数据/未接入时安全跳过。
    """
    if not competitor_report:
        add_heading(doc, "十一、竞品投放对比", level=1, font_name=font_name)
        add_paragraph(doc, "（本次采集数据源不足 2 家，跳过竞品对比）", font_name, size=9,
                      color=RGBColor(0x99, 0x99, 0x99))
        return

    add_heading(doc, "十一、竞品投放对比（v10 新增）", level=1, font_name=font_name)

    # 要点
    highlights = competitor_report.get("highlights", []) or []
    for h in highlights[:6]:
        add_paragraph(doc, f"• {h}", font_name, size=10.5)

    # ── 11.1 强度 TOP10 柱状图 + 排行表 ──
    leaders = competitor_report.get("intensity_leaderboard", []) or []
    if leaders:
        add_heading(doc, "11.1 投放强度排行榜 TOP10", level=2, font_name=font_name)
        # 柱状图
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            registered = _register_mpl_chinese_fonts()
            if not registered:
                plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
                plt.rcParams["axes.unicode_minus"] = False

            names = [(m.get("app_name") or m.get("app_key", "?"))[:10] for m in leaders[:10]]
            scores = [m.get("intensity_score", 0) for m in leaders[:10]]
            fig, ax = plt.subplots(figsize=(7, 3.8))
            colors = ["#1F497D"] + ["#4A7FB5"] * (len(scores) - 1)
            ax.bar(range(len(scores)), scores, color=colors, edgecolor="white")
            ax.set_xticks(range(len(scores)))
            ax.set_xticklabels(names, rotation=30, ha="right", fontsize=8)
            ax.set_ylabel("投放强度分")
            ax.set_title("竞品投放强度 TOP10")
            ax.grid(True, axis="y", alpha=0.3)
            plt.tight_layout()
            import tempfile
            chart_fd, chart_path = tempfile.mkstemp(suffix=".png")
            os.close(chart_fd)
            try:
                plt.savefig(chart_path, dpi=150, bbox_inches="tight")
                doc.add_picture(chart_path, width=Inches(6.0))
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            finally:
                # v10.3: plt.close 进 finally——savefig 异常时 Figure 不再泄漏
                try:
                    plt.close(fig)
                except Exception:
                    pass
                try:
                    os.unlink(chart_path)
                except OSError:
                    pass
        except Exception as e:
            add_paragraph(doc, f"（强度柱状图失败: {e}）", font_name, size=9,
                          color=RGBColor(0xCC, 0x00, 0x00))
        # 排行表
        rows = []
        for i, m in enumerate(leaders[:10], 1):
            rows.append([
                str(i),
                m.get("app_name") or m.get("app_key", ""),
                m.get("category", ""),
                f"{m.get('intensity_score', 0):.1f}",
                f"帧{m.get('carousel_count', 0)}/品{m.get('product_count', 0)}"
                f"/广{m.get('text_ad_count', 0)}",
            ])
        _add_simple_table(doc, ["排名", "数据源", "类别", "强度分", "帧/品/广"], rows, font_name)

    # ── 11.2 同类别对比要点 ──
    by_cat = competitor_report.get("by_category", []) or []
    if by_cat:
        add_heading(doc, "11.2 同类别横向对比", level=2, font_name=font_name)
        for cat in by_cat[:5]:
            add_paragraph(
                doc,
                f"【{cat.get('category', '')}】{cat.get('member_count', 0)} 家 · "
                f"强度第一：{cat.get('intensity_leader', '')}",
                font_name, size=10.5, bold=True)
            for h in (cat.get("highlights", []) or [])[:3]:
                add_paragraph(doc, f"  • {h}", font_name, size=9.5)
            if cat.get("hotsales_top3"):
                themes = "、".join(f"{t}({n})" for t, n in cat["hotsales_top3"][:3])
                add_paragraph(doc, f"  集体主题：{themes}", font_name, size=9.5)

    # ── 11.3 跨平台分布 ──
    platforms = competitor_report.get("by_platform", []) or []
    if platforms:
        add_heading(doc, "11.3 跨平台投放分布", level=2, font_name=font_name)
        _PLATFORM_CN = {"app": "APP首页", "website": "机构官网", "media": "财经媒体",
                        "forum": "财经论坛", "social": "自媒体"}
        rows = [[_PLATFORM_CN.get(p.get("platform", ""), p.get("platform", "")),
                 str(p.get("total_sources", 0)), str(p.get("total_items", 0)),
                 f"{p.get('avg_intensity', 0):.1f}", p.get("top_source", "")]
                for p in platforms]
        _add_simple_table(doc, ["平台", "数据源数", "投放量", "平均强度", "最强来源"], rows, font_name)

    # ── 11.4 广告语相似对 ──
    sim_pairs = competitor_report.get("similarity_pairs", []) or []
    if sim_pairs:
        add_heading(doc, "11.4 广告语相似对（话术重叠检测）", level=2, font_name=font_name)
        rows = [[p.get("app_a", ""), p.get("app_b", ""), f"{p.get('jaccard', 0):.2f}",
                 "、".join((p.get("common_phrases", []) or [])[:4])]
                for p in sim_pairs]
        _add_simple_table(doc, ["数据源 A", "数据源 B", "相似度", "共同短语"], rows, font_name)

    # ── 11.5 素材复用检测 ──
    shared = competitor_report.get("shared_assets", {}) or {}
    if shared:
        add_heading(doc, "11.5 素材复用检测（同图多投）", level=2, font_name=font_name)
        add_paragraph(doc, f"共检测到 {len(shared)} 组广告图被多家数据源复用：", font_name, size=10.5)
        for h, usages in list(shared.items())[:10]:
            apps = {u.get("app_name", "?") for u in usages}
            ocr_hint = (usages[0].get("ocr_text", "") or "")[:30]
            add_paragraph(
                doc,
                f"  • 素材 {h[:8]}… 被 {len(apps)} 家使用（{'、'.join(list(apps)[:4])}"
                f"{'…' if len(apps) > 4 else ''}）{('｜' + ocr_hint) if ocr_hint else ''}",
                font_name, size=9.5)


def _add_simple_table(doc, headers: List[str], rows: List[List[str]], font_name: str):
    """v10: 简易表格（竞品板块用）。"""
    if not rows:
        return
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Light Grid Accent 1"
    for j, h in enumerate(headers):
        cell = table.rows[0].cells[j]
        cell.text = h
        for p in cell.paragraphs:
            for r in p.runs:
                set_run_font(r, font_name, size=9, bold=True)
    for row in rows:
        cells = table.add_row().cells
        for j, val in enumerate(row):
            cells[j].text = str(val)
            for p in cells[j].paragraphs:
                for r in p.runs:
                    set_run_font(r, font_name, size=9)


def _add_trend_chart(doc, storage, runs, font_name: str):
    """用 matplotlib 画折线图并嵌入 docx"""
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        add_paragraph(doc, "（matplotlib 未安装，跳过趋势图）", font_name, size=9, color=RGBColor(0x99, 0x99, 0x99))
        return

    # 配置中文字体（注册一次，结果缓存到模块级）
    registered = _register_mpl_chinese_fonts()
    if not registered:
        # 兜底：rcParams 直接配 Windows 系统字体
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False

    # 收集数据：每个 run 的帧数 / 产品数
    timestamps = []
    frame_counts = []
    product_counts = []
    for run in reversed(runs):  # 按时间正序
        timestamps.append(run.ts[:16])
        frame_counts.append(storage.count_frames(run.id))
        product_counts.append(storage.count_products(run.id))

    if not timestamps:
        add_paragraph(doc, "（无 run 数据，跳过趋势图）", font_name, size=9, color=RGBColor(0x99, 0x99, 0x99))
        return

    fig, ax1 = plt.subplots(figsize=(7, 3.5))
    ax1.plot(timestamps, frame_counts, marker="o", color="#1F497D", label="轮播帧数")
    ax1.plot(timestamps, product_counts, marker="s", color="#CC6600", label="产品数")
    ax1.set_xlabel("时间")
    ax1.set_ylabel("数量")
    ax1.set_title("多时点采集趋势")
    ax1.legend()
    ax1.grid(True, alpha=0.3)
    plt.xticks(rotation=30, ha="right")
    plt.tight_layout()

    # 导出 PNG 到临时文件（保证 finally 块能清掉）
    import tempfile
    chart_fd, chart_path = tempfile.mkstemp(suffix=".png")
    os.close(chart_fd)
    try:
        t0 = time.time()
        plt.savefig(chart_path, dpi=150, bbox_inches="tight")
        chart_size = os.path.getsize(chart_path) // 1024
        print(f"  趋势图渲染: {time.time()-t0:.2f}s ({chart_size} KB)")
        doc.add_picture(chart_path, width=Inches(6.0))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    except Exception as e:
        add_paragraph(doc, f"（趋势图插入失败: {e}）", font_name, size=9, color=RGBColor(0xCC, 0x00, 0x00))
    finally:
        # v10.3: plt.close 进 finally——savefig 异常时 Figure 不再泄漏
        try:
            plt.close(fig)
        except Exception:
            pass
        try:
            os.unlink(chart_path)
        except OSError:
            pass


def _add_crawl_health_section(doc, health_report: Optional[dict], font_name: str):
    """v10.2 分析强化 E：板块 12 源健康度与采集质量。

    消费 crawl_health.build_source_health() 输出；None/空数据时整节跳过。
    """
    if not health_report or not health_report.get("total_sources"):
        return

    add_heading(doc, "十二、源健康度与采集质量（v10.2 新增）", level=1, font_name=font_name)

    from crawl_health import ERROR_TYPE_CN
    total = health_report.get("total_sources", 0)
    ok_count = health_report.get("ok_count", 0)
    rate = health_report.get("success_rate", 0.0)
    lookback = health_report.get("lookback_runs", 0)
    add_paragraph(
        doc,
        f"• 本次监控 {total} 个数据源，成功 {ok_count} 家，成功率 {rate:.0%}"
        + (f"（历史规律回看最近 {lookback} 次 run）" if lookback else "（单次模式，无历史回看）"),
        font_name, size=10.5)

    # 失败原因分布
    dist = health_report.get("error_type_distribution") or {}
    if dist:
        add_heading(doc, "12.1 失败原因分布", level=2, font_name=font_name)
        rows = [[ERROR_TYPE_CN.get(k, k), str(v),
                 f"{v / max(1, sum(dist.values())):.0%}"]
                for k, v in sorted(dist.items(), key=lambda kv: -kv[1])]
        _add_simple_table(doc, ["错误类型", "源数", "占比"], rows, font_name)

    # 降级源清单（连续失败 >= 阈值）
    degraded = health_report.get("degraded_sources") or []
    if degraded:
        add_heading(doc, "12.2 连续失败降级源（需人工介入）", level=2, font_name=font_name)
        recommendations = health_report.get("recommendations") or {}
        rows = [[d.get("source_name", ""), d.get("source_type", "app"),
                 str(d.get("consecutive_failures", 0)),
                 f"{d.get('recent_success_rate', 0):.0%}",
                 ERROR_TYPE_CN.get(d.get("error_type", ""), d.get("error_type", "unknown")),
                 recommendations.get(d.get("source_key", ""), "")]
                for d in degraded[:15]]
        _add_simple_table(
            doc, ["数据源", "类型", "连续失败", "近期成功率", "最近错误", "处置建议"],
            rows, font_name)
    else:
        add_paragraph(doc, "• 无连续失败降级源，全部数据源健康。", font_name, size=10.5)


def _add_intensity_trend_section(doc, trend_report: Optional[dict], font_name: str):
    """v10.2 分析强化 F：11.6 广告强度多期趋势（近 N 期 DB 复算）。

    消费 competitor_comparator.intensity_trend() 输出；
    None / 少于 2 个 run / 无序列时整节跳过。
    """
    if not trend_report:
        return
    runs = trend_report.get("runs") or []
    series = trend_report.get("series") or {}
    if len(runs) < 2 or not series:
        return

    add_heading(doc, f"11.6 广告强度多期趋势（近 {len(runs)} 期，v10.2 新增）",
                level=2, font_name=font_name)

    run_labels = [r.get("ts", "")[:10] or f"run{r.get('run_id', '?')}" for r in runs]
    add_paragraph(doc, f"• 期次：{' → '.join(run_labels)}（由旧到新）", font_name, size=9.5,
                  color=RGBColor(0x66, 0x66, 0x66))

    risers = trend_report.get("risers") or []
    fallers = trend_report.get("fallers") or []
    if risers:
        names = [series[k].get("app_name", k) for k in risers[:5]]
        add_paragraph(doc, f"• 投放强度上升：{('、'.join(names))}", font_name, size=10.5)
    if fallers:
        names = [series[k].get("app_name", k) for k in fallers[:5]]
        add_paragraph(doc, f"• 投放强度回落：{('、'.join(names))}", font_name, size=10.5)

    # 逐源分数表（按 |delta| 排序，最多 15 行）
    ordered = sorted(series.items(),
                     key=lambda kv: abs(kv[1].get("delta", 0.0)), reverse=True)
    rows = []
    for key, entry in ordered[:15]:
        scores = entry.get("scores") or []
        score_str = " → ".join(f"{s:.0f}" for s in scores)
        rows.append([entry.get("app_name", key), score_str,
                     f"{entry.get('delta', 0.0):+.1f}", entry.get("trend_cn", "")])
    _add_simple_table(doc, ["数据源", "各期强度分", "净变化", "趋势"], rows, font_name)


def _add_alert_section(doc, alert_report: Optional[dict], font_name: str):
    """v10.5 板块 13：舆情异动预警。消费 alert_engine.build_alert_report 输出；
    None/无告警且无上期数据时整节跳过。"""
    if not alert_report:
        return
    alerts = alert_report.get("alerts") or []
    if not alerts and not alert_report.get("has_prev"):
        return

    add_heading(doc, "十三、舆情异动预警（v10.5 新增）", level=1, font_name=font_name)

    stats = alert_report.get("stats") or {}
    counts = alert_report.get("counts") or {}
    prev_note = "已对比上期快照" if alert_report.get("has_prev") else "无上期数据，环比规则未启用"
    add_paragraph(
        doc,
        f"• 本期文本样本：新闻 {stats.get('news_count', 0)} 条 / 帖子 {stats.get('post_count', 0)} 条，"
        f"广告量 {stats.get('ad_count', 0)}（{prev_note}）",
        font_name, size=10.5)

    if not alerts:
        add_paragraph(doc, "✅ 未触发任何预警规则，舆情整体平稳。", font_name, size=10.5)
        return

    add_paragraph(
        doc,
        f"• 共触发 {len(alerts)} 条预警：高 {counts.get('high', 0)} / "
        f"中 {counts.get('medium', 0)} / 低 {counts.get('low', 0)}",
        font_name, size=10.5)
    _LEVEL_CN = {"high": "高", "medium": "中", "low": "低"}
    rows = [[_LEVEL_CN.get(a.get("level", ""), a.get("level", "")),
             a.get("title", ""), a.get("detail", "")] for a in alerts]
    _add_simple_table(doc, ["级别", "预警", "详情"], rows, font_name)


# ============================================================================
# v11 板块 14：广告位横向对比（矩阵 / 差异 / 可视化）
# ============================================================================

_DIFF_KIND_CN = {
    "slot_monopoly": "独占位",
    "volume_gap": "投放量差异",
    "intensity_gap": "文案强度差异",
    "intent_divergence": "意图分歧",
    "theme_divergence": "主题分歧",
    "slot_coverage_gap": "覆盖率差异",
}


def _add_ad_slot_chart(doc, report: dict, font_name: str):
    """广告位横向对比可视化：机构 × 广告位投放量分组柱状图。

    纯 matplotlib Agg，临时 PNG 在 finally 清理（沿用趋势图模板）。
    """
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        add_paragraph(doc, "（matplotlib 未安装，跳过广告位对比图）", font_name, size=9,
                      color=RGBColor(0x99, 0x99, 0x99))
        return

    insts = (report.get("by_institution") or [])[:8]
    slots = (report.get("by_slot") or [])[:5]
    if not insts or not slots:
        add_paragraph(doc, "（广告位数据不足，跳过对比图）", font_name, size=9,
                      color=RGBColor(0x99, 0x99, 0x99))
        return

    # 每个机构在每个广告位上的 item_count
    slot_labels = [f"{s.get('slot_label', '')}·{s.get('normalized_position', '')}"[:14]
                   for s in slots]
    names = [i.get("source_name", "")[:10] for i in insts]
    data: Dict[str, List[int]] = {label: [0] * len(insts) for label in slot_labels}
    for idx, inst in enumerate(insts):
        key = inst.get("source_key", "")
        for s_idx, s in enumerate(slots):
            for row in s.get("institutions", []):
                if row.get("source_key") == key:
                    data[slot_labels[s_idx]][idx] = int(row.get("items", 0) or 0)
                    break

    if not _register_mpl_chinese_fonts():
        plt.rcParams["font.sans-serif"] = ["Microsoft YaHei", "SimHei", "DejaVu Sans"]
        plt.rcParams["axes.unicode_minus"] = False

    n_slots = len(slot_labels)
    fig, ax = plt.subplots(figsize=(9, 4.2))
    x = list(range(len(names)))
    width = max(0.12, 0.72 / max(1, n_slots))
    colors = ["#1F497D", "#CC6600", "#2E8B57", "#8A2BE2", "#C0392B"]
    for s_idx, label in enumerate(slot_labels):
        offset = (s_idx - (n_slots - 1) / 2) * width
        ax.bar([pos + offset for pos in x], data[label], width,
               label=label, color=colors[s_idx % len(colors)])
    ax.set_xticks(x)
    ax.set_xticklabels(names, rotation=30, ha="right", fontsize=8)
    ax.set_ylabel("素材条数", fontsize=9)
    ax.set_title("各机构广告位投放量对比（TOP 8 机构 × TOP 5 位）", fontsize=11)
    ax.legend(fontsize=7)
    ax.grid(axis="y", alpha=0.3)
    plt.tight_layout()

    import tempfile
    chart_fd, chart_path = tempfile.mkstemp(suffix=".png")
    os.close(chart_fd)
    try:
        plt.savefig(chart_path, dpi=150, bbox_inches="tight")
        doc.add_picture(chart_path, width=Inches(6.2))
        doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
    except Exception as e:
        add_paragraph(doc, f"（广告位对比图插入失败: {e}）", font_name, size=9,
                      color=RGBColor(0xCC, 0x00, 0x00))
    finally:
        try:
            plt.close(fig)
        except Exception:
            pass
        try:
            os.unlink(chart_path)
        except OSError:
            pass


def _add_ad_slot_section(doc, ad_slot_report: Optional[dict], font_name: str):
    """v11 板块 14：横向广告位数据对比分析（Data → Insights → Visualization）。

    None / 空数据时整节跳过，不产生空壳章节（与板块 12/13 一致）。
    """
    if not ad_slot_report:
        return
    slot_rows = ad_slot_report.get("by_slot") or []
    inst_rows = ad_slot_report.get("by_institution") or []
    if not slot_rows and not inst_rows:
        return

    add_heading(doc, "十四、广告位横向对比分析", level=1, font_name=font_name)
    add_paragraph(doc,
                  "口径：广告位按「位类型 + 归一化位置」跨机构对齐；强度分=广告话术关键词命中数，"
                  "仅用于同一广告位内相对比较。", font_name, size=9.5,
                  color=RGBColor(0x66, 0x66, 0x66))

    # 14.1 采集完整性 / 可比性
    add_heading(doc, "14.1 采集完整性与可比性", level=2, font_name=font_name)
    completeness = ad_slot_report.get("completeness") or {}
    if completeness:
        add_paragraph(doc,
                      f"• 覆盖机构 {completeness.get('sources_with_slots', 0)}/"
                      f"{completeness.get('total_sources', 0)}（"
                      f"{completeness.get('coverage_ratio', 0):.0%}），"
                      f"归一化广告位 {completeness.get('total_slots', 0)} 个",
                      font_name, size=10.5)
    for note in ad_slot_report.get("comparability") or []:
        add_paragraph(doc, f"• {note}", font_name, size=10.5)
    for h in (ad_slot_report.get("highlights") or [])[:4]:
        add_paragraph(doc, f"• {h}", font_name, size=10.5)

    # 14.2 机构 × 广告位矩阵
    if slot_rows:
        add_heading(doc, "14.2 广告位 × 机构对比矩阵", level=2, font_name=font_name)
        rows = []
        for s in slot_rows[:15]:
            insts = s.get("institutions") or []
            top = insts[0] if insts else {}
            rows.append([
                f"{s.get('slot_label', '')}·{s.get('normalized_position', '')}",
                str(s.get("institution_count", 0)),
                str(s.get("total_items", 0)),
                str(s.get("avg_ad_score", 0)),
                f"{top.get('source_name', '')}（{top.get('items', 0)}）" if top else "-",
                " / ".join(s.get("theme_top") or []) or "-",
            ])
        _add_simple_table(doc, ["广告位", "机构数", "素材数", "平均强度", "投放最多", "主要主题"],
                          rows, font_name)

    # 14.3 差异识别
    diffs = ad_slot_report.get("differences") or []
    if diffs:
        add_heading(doc, "14.3 差异识别", level=2, font_name=font_name)
        rows = [[_DIFF_KIND_CN.get(d.get("kind", ""), d.get("kind", "")),
                 f"{d.get('slot', '')}·{d.get('position', '')}",
                 d.get("metric", ""), d.get("note", "")] for d in diffs[:25]]
        _add_simple_table(doc, ["差异类型", "广告位", "维度", "说明"], rows, font_name)

    # 14.4 可视化
    add_heading(doc, "14.4 横向对比可视化", level=2, font_name=font_name)
    _add_ad_slot_chart(doc, ad_slot_report, font_name)


def create_word_report(results, output_path: str, fonts_dir: str, embed_fonts: bool = True,
                       diffs=None, storage=None, runs=None,
                       with_trend: bool = True,
                       commentary: Optional[dict] = None,
                       competitor_report: Optional[dict] = None,
                       health_report: Optional[dict] = None,
                       intensity_trend_report: Optional[dict] = None,
                       alert_report: Optional[dict] = None,
                       ad_slot_report: Optional[dict] = None) -> str:
    """生成汇总Word报告

    板块结构（v11 新增板块 14「广告位横向对比」；v10.2 新增板块 12「源健康度」与 11.6「强度多期趋势」）：
      0. 封面 + 报告概览
      1. Banner 汇总清单（跨 APP）
      2. 页面模块（导航 / 卡片 / 活动入口）
      3. 采集元信息（全局）+ 整页截图
      4. 多 APP / 多时点对比趋势（可选）
      5. 自动点评意见（统计型 + 趋势型 + 可选 LLM）
      6~10. v8 多数据源板块（新闻/舆论/文字广告/视频/跨源）
      11. 竞品投放对比（v10：强度 TOP10 / 品类矩阵 / 相似对 / 素材复用）
          + 11.6 广告强度多期趋势（v10.2，intensity_trend_report 传入时）
      12. 源健康度与采集质量（v10.2，health_report 传入时）
      13. 舆情异动预警（v10.5，alert_report 传入时）
      14. 广告位横向对比分析（v11，ad_slot_report 传入时）
      15. 按 APP 分章节（每章 4 节）

    Args:
        commentary: generate_full_commentary 返回的 dict；None 则自动生成
        competitor_report: competitor_comparator.full_competitor_report 返回的 dict；
                           None 且数据源 ≥2 时自动生成
        health_report: crawl_health.build_source_health 返回的 dict（v10.2）；
                       None 则不渲染板块 12
        intensity_trend_report: competitor_comparator.intensity_trend 返回的 dict（v10.2）；
                                None / 历史不足 2 期则不渲染 11.6
        ad_slot_report: ad_slot_comparator.full_ad_slot_report 返回的 dict（v11）；
                        None 则不渲染板块 14
    """
    # 判断是否有思源字体可用
    from font_embedder import get_default_font_configs
    font_configs = get_default_font_configs(fonts_dir)
    use_embed_font = bool(font_configs) and embed_fonts
    font_name = EMBED_FONT_NAME if use_embed_font else FALLBACK_FONT_NAME
    font_name_serif = EMBED_FONT_NAME_SERIF if use_embed_font else FALLBACK_FONT_NAME

    print(f"\n生成Word报告: {output_path}")
    print(f"  字体: {font_name} ({'嵌入' if use_embed_font else '降级不嵌入'})")

    doc = Document()

    # 设置默认样式字体
    style = doc.styles["Normal"]
    style.font.name = font_name
    style.font.size = Pt(10.5)
    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.find(qn("w:rFonts"))
    if rFonts is None:
        rFonts = OxmlElement("w:rFonts")
        rPr.insert(0, rFonts)
    rFonts.set(qn("w:eastAsia"), font_name)
    rFonts.set(qn("w:ascii"), font_name)
    rFonts.set(qn("w:hAnsi"), font_name)

    # ===== 封面 =====
    # 确保标题完整显示在一行（不自动换行）
    title = doc.add_heading(level=0)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    # 使用完整标题，避免被截断或换行
    title_text = "金融APP广告位监控分析报告"
    run = title.add_run(title_text)
    set_run_font(run, font_name_serif, size=24, bold=True, color=RGBColor(0x1F, 0x49, 0x7D))
    # 设置段落不自动换行
    title.paragraph_format.keep_together = True
    title.paragraph_format.keep_with_next = True

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(f"采集日期：{datetime.now().strftime('%Y年%m月%d日')}")
    set_run_font(run, font_name, size=12)

    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    # v8 BUG FIX: 旧文案写死 "130+家"，但 v8 已扩到 151 家 APP + 59 个官网/媒体/论坛/自媒体源。
    # 改为从 app_registry.APPS 动态拉总数，类别名一并跟上版本。
    _SOURCE_TYPE_CN = {
        "app": "APP首页", "website": "机构官网", "media": "财经媒体",
        "forum": "财经论坛", "social": "自媒体",
    }
    try:
        from app_registry import APPS
        app_total = len(APPS)
        src_types = {cfg.source_type for cfg in APPS.values()}
        type_names = [_SOURCE_TYPE_CN.get(t, t) for t in sorted(src_types)]
        scope_text = (
            f"监控范围：{app_total} 家金融APP（{len(src_types)} 类数据源："
            + "、".join(type_names) + "）"
        )
    except Exception:
        scope_text = f"监控范围：{len(results)} 家金融APP（本次采集）"
    run = p.add_run(scope_text)
    set_run_font(run, font_name, size=11, color=RGBColor(0x66, 0x66, 0x66))

    doc.add_page_break()

    # ===== 报告概览 =====
    add_heading(doc, "报告概览", level=1, font_name=font_name)

    success_count = sum(1 for r in results if r.success)
    partial_count = sum(1 for r in results if r.scrapable == "partial")
    none_count = sum(1 for r in results if r.scrapable == "none")
    total_products = sum(len(r.products) for r in results)
    total_frames = sum(len(r.carousel_frames) for r in results)

    overview = [
        f"监控APP总数：{len(results)} 家",
        f"成功爬取：{success_count} 家",
        f"部分可爬（降级处理）：{partial_count} 家",
        f"不可爬（标注指引）：{none_count} 家",
        f"采集推荐产品总数：{total_products} 个",
        f"采集轮播广告帧总数：{total_frames} 帧",
        f"数据获取方式：H5/WAP模拟访问（Playwright，非登录公开页面）",
        f"广告语提取方式：OCR(tesseract chi_sim+eng) + 视觉模型双重校验",
        f"字体方案：{'思源黑体/宋体嵌入（任何机器不缺字体）' if use_embed_font else '降级使用Windows自带字体（未嵌入）'}",
    ]
    for line in overview:
        add_paragraph(doc, f"• {line}", font_name, size=10.5)

    doc.add_page_break()

    # ===== 板块 1: Banner 汇总清单 =====
    add_banner_summary(doc, results, font_name)
    doc.add_page_break()

    # ===== 板块 2: 页面模块汇总 =====
    add_page_module_summary(doc, results, font_name)
    doc.add_page_break()

    # ===== 板块 3: 全局元信息 + 整页截图 =====
    add_global_meta(doc, results, font_name)
    doc.add_page_break()

    # ===== 板块 4: 对比趋势（可选） =====
    if with_trend:
        add_trend_section(doc, diffs or [], font_name, storage=storage, runs=runs)
        doc.add_page_break()

    # ===== 板块 5: 自动点评（v7.4 新增） =====
    if commentary is None:
        # 自动生成（统计型 + 趋势型；不调用 LLM）
        from commentary_engine import generate_full_commentary
        commentary = generate_full_commentary(results, diffs=diffs, with_llm=False)
    add_commentary_section(doc, commentary, font_name)
    doc.add_page_break()

    # ===== v8 新板块：六~十（全部空数据安全） =====
    # 六、媒体新闻监测
    add_news_section(doc, results, font_name)
    doc.add_page_break()
    # 七、舆论监控
    add_opinion_section(doc, results, font_name, commentary=commentary)
    doc.add_page_break()
    # 八、文字广告汇总
    add_text_ad_section(doc, results, font_name)
    doc.add_page_break()
    # 九、视频广告（阶段2）
    add_video_section(doc, results, font_name)
    doc.add_page_break()
    # 十、跨源横向对比
    add_cross_source_section(doc, results, font_name, commentary=commentary)
    doc.add_page_break()

    # ===== v10 板块 11: 竞品投放对比 =====
    if competitor_report is None and len(results) >= 2:
        try:
            from competitor_comparator import full_competitor_report
            competitor_report = full_competitor_report(results)
        except Exception as e:
            print(f"  ⚠️ 竞品分析生成失败: {e}")
    if competitor_report:
        _add_competitor_section(doc, competitor_report, font_name)
        # v10.2 分析强化 F：11.6 广告强度多期趋势（挂在竞品板块之后）
        _add_intensity_trend_section(doc, intensity_trend_report, font_name)
        doc.add_page_break()

    # ===== v10.2 板块 12: 源健康度与采集质量 =====
    _add_crawl_health_section(doc, health_report, font_name)

    # ===== v10.5 板块 13: 舆情异动预警 =====
    _add_alert_section(doc, alert_report, font_name)

    # ===== v11 板块 14: 广告位横向对比分析（无广告位数据时自动跳过）=====
    if ad_slot_report is None and len(results) >= 2:
        try:
            from ad_slot_comparator import full_ad_slot_report
            ad_slot_report = full_ad_slot_report(results)
        except Exception as e:
            print(f"  ⚠️ 广告位对比生成失败: {e}")
    _add_ad_slot_section(doc, ad_slot_report, font_name)
    doc.add_page_break()

    # ===== 按APP分章节（按类别顺序）=====
    from app_registry import CATEGORY_ORDER
    def category_order_key(r):
        cat = ""
        for app_key in [r.app_key]:
            try:
                from app_registry import get_app
                cat = get_app(app_key).category
            except Exception:
                pass
        return (CATEGORY_ORDER.index(cat) if cat in CATEGORY_ORDER else 99, r.app_name)

    sorted_results = sorted(results, key=category_order_key)

    current_category = ""
    for result in sorted_results:
        # 类别分隔
        try:
            from app_registry import get_app
            cat = get_app(result.app_key).category
        except Exception:
            cat = result.category
        if cat != current_category:
            current_category = cat
            add_heading(doc, f"【{cat}】", level=1, font_name=font_name)

        # APP章节标题
        emoji = {"full": "✅", "partial": "🟡", "none": "❌"}.get(result.scrapable, "")
        add_heading(doc, f"{emoji} {result.app_name}", level=2, font_name=font_name)

        # 不可爬的APP：只放元信息+手动指引
        if result.scrapable == "none":
            add_meta_info(doc, result, font_name)
            add_manual_hint_section(doc, result, font_name)
            doc.add_page_break()
            continue

        # 4类内容
        add_meta_info(doc, result, font_name)
        add_product_list(doc, result, font_name)
        add_carousel_frames(doc, result, font_name)
        add_page_positions(doc, result, font_name)

        doc.add_page_break()

    # ===== 保存 =====
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    doc.save(output_path)
    print(f"  ✅ Word已生成: {output_path}")

    # ===== 嵌入字体 =====
    if use_embed_font and font_configs:
        print(f"  嵌入字体到docx...")
        from font_embedder import embed_fonts_into_docx
        ok = embed_fonts_into_docx(output_path, font_configs, subset=True)
        if ok:
            print(f"  ✅ 字体嵌入完成")
        else:
            print(f"  ⚠️ 字体嵌入失败，文档仍可用（依赖系统字体）")
    else:
        print(f"  ⚠️ 未嵌入字体（无思源字体文件或已禁用），文档依赖打开机器的字体")

    return output_path


if __name__ == "__main__":
    print("word_exporter 模块自测")
    print("  此模块需要 ScrapeResult 列表，请在 run.py 流程中调用")
