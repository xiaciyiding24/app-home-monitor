# -*- coding: utf-8 -*-
"""
share_exporter.py - 广告图分享/导出模块（v10.4 新增）

把采集到的轮播广告帧转成三种可直接分享的产物：

1. ZIP 图包（export_image_zip）
   按 APP 分目录 + manifest.json（机器可读清单）+ index.csv（Excel 可开）+ README.txt
2. 自包含单文件 HTML 画廊（generate_html_gallery）
   图片 base64 内嵌，单文件可直接发微信/钉钉/邮件，支持按 APP 筛选
3. 单图分享卡片（make_share_card）
   Pillow 合成：广告图 + 底部信息栏（来源/采集时间/广告语），适合单张转发

设计原则（与项目一致）：
- 纯函数优先、异常 fail-open（分享失败不阻断主流程）
- 不新增依赖：zipfile/csv/json/base64 标准库 + 既有 Pillow
"""

from __future__ import annotations

import base64
import csv
import html
import io
import json
import os
import re
import zipfile
from datetime import datetime
from typing import Dict, List, Optional

# 分享卡片画布宽度（px）
CARD_WIDTH = 1080
# 卡片底部信息栏高度（px）
CARD_INFO_HEIGHT = 180
# HTML 画廊内嵌图片前的最大边长（px，控制单文件体积）
HTML_EMBED_MAX_SIDE = 1200
# 卡片模式最多生成的卡片数（防 210 源全量时产物爆炸）
MAX_CARDS = 20


def _safe_name(name: str) -> str:
    """目录/文件名净化（去 Windows 非法字符），空名降级为 unknown。"""
    if not name:
        return "unknown"
    s = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", str(name)).strip()
    return s or "unknown"


def collect_share_items(results, only_with_image: bool = True) -> List[Dict]:
    """从 ScrapeResult 列表归一化出可分享的广告图条目。

    Returns: [{app_name, frame_index, image_path, image_url, ocr_text,
               link_url, page_position, page_url, collected_at}, ...]
    """
    items: List[Dict] = []
    for r in results or []:
        app_name = getattr(r, "app_name", "") or getattr(r, "app_key", "") or "unknown"
        collected_at = getattr(r, "timestamp", "") or ""
        for f in getattr(r, "carousel_frames", []) or []:
            image_path = getattr(f, "image_path", "") or ""
            if only_with_image and (not image_path or not os.path.isfile(image_path)):
                continue
            items.append({
                "app_name": app_name,
                "frame_index": getattr(f, "frame_index", 0) or 0,
                "image_path": image_path,
                "image_url": getattr(f, "image_url", "") or "",
                "ocr_text": (getattr(f, "ocr_text", "") or "").strip(),
                "link_url": getattr(f, "link_url", "") or "",
                "page_position": getattr(f, "page_position", "") or "",
                "page_url": getattr(f, "page_url", "") or "",
                "collected_at": collected_at,
            })
    return items


# ============================================================================
# 1. ZIP 图包
# ============================================================================
def export_image_zip(results, output_path: str) -> Dict:
    """把全部广告图打包为 ZIP（按 APP 分目录 + 清单文件）。

    Returns: {"path": zip 路径, "count": 图片数}；无图时 count=0 仍产出清单。
    """
    items = collect_share_items(results)
    output_path = str(output_path)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    manifest_items = []
    used_names: Dict[str, set] = {}
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as z:
        for it in items:
            app_dir = _safe_name(it["app_name"])
            ext = os.path.splitext(it["image_path"])[1] or ".png"
            base_name = f"frame_{it['frame_index']}{ext}"
            # 同 APP 同名冲突（多页采集）时加序号
            seen = used_names.setdefault(app_dir, set())
            n = 1
            while base_name in seen:
                base_name = f"frame_{it['frame_index']}_{n}{ext}"
                n += 1
            seen.add(base_name)
            arcname = f"{app_dir}/{base_name}"
            try:
                z.write(it["image_path"], arcname)
            except Exception:
                continue
            entry = dict(it)
            entry["file"] = arcname
            manifest_items.append(entry)

        generated_at = datetime.now().isoformat(timespec="seconds")
        apps_count: Dict[str, int] = {}
        for m in manifest_items:
            apps_count[m["app_name"]] = apps_count.get(m["app_name"], 0) + 1
        manifest = {
            "generated_at": generated_at,
            "total_images": len(manifest_items),
            "apps": apps_count,
            "items": [
                {k: m[k] for k in ("app_name", "frame_index", "file", "ocr_text",
                                   "image_url", "link_url", "page_position",
                                   "collected_at")}
                for m in manifest_items
            ],
        }
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

        # index.csv（utf-8-sig 让 Excel 直接开不乱码）
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["APP", "帧序号", "广告语(OCR)", "包内文件",
                         "原始图片URL", "跳转链接", "页面位置", "采集时间"])
        for m in manifest_items:
            writer.writerow([m["app_name"], m["frame_index"], m["ocr_text"],
                             m["file"], m["image_url"], m["link_url"],
                             m["page_position"], m["collected_at"]])
        z.writestr("index.csv", "\ufeff" + buf.getvalue())

        readme = (
            "app-home-monitor 广告图分享包（v10.4）\n"
            f"生成时间：{generated_at}\n"
            f"共 {len(manifest_items)} 张广告图，来自 {len(apps_count)} 个数据源。\n\n"
            "目录说明：\n"
            "  {APP名}/frame_N.*   轮播广告图（按帧编号）\n"
            "  manifest.json       机器可读清单（广告语/原链接/跳转链接）\n"
            "  index.csv           Excel 可直接打开的汇总表\n\n"
            "合规提示：图片抓取自各机构非登录公开页面，仅用于内部竞品监测与合规留痕，"
            "请勿用于商业再分发。\n"
        )
        z.writestr("README.txt", readme)

    return {"path": output_path, "count": len(manifest_items)}


# ============================================================================
# 2. 自包含单文件 HTML 画廊
# ============================================================================
def _image_to_data_uri(image_path: str, max_side: int = HTML_EMBED_MAX_SIDE) -> str:
    """读图为 base64 data URI；大图先缩到 max_side 控制体积。失败返回 ""。"""
    try:
        from PIL import Image
        with Image.open(image_path) as img:
            img = img.convert("RGB")
            if max(img.size) > max_side:
                img.thumbnail((max_side, max_side), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=85)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception:
        # 兜底：Pillow 读不了就按原字节内嵌（png/jpg 常见魔数粗判）
        try:
            with open(image_path, "rb") as f:
                body = f.read(5 * 1024 * 1024)
            if body[:8] == b"\x89PNG\r\n\x1a\n":
                mime = "image/png"
            elif body[:2] == b"\xff\xd8":
                mime = "image/jpeg"
            else:
                return ""
            return f"data:{mime};base64," + base64.b64encode(body).decode("ascii")
        except Exception:
            return ""


def generate_html_gallery(results, output_path: str, max_images: int = 200) -> Dict:
    """生成自包含单文件 HTML 画廊（图片 base64 内嵌，单文件可分享）。

    Returns: {"path": html 路径, "count": 内嵌图片数}
    """
    items = collect_share_items(results)[:max_images]
    output_path = str(output_path)
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)

    apps = sorted({it["app_name"] for it in items})
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cards_html = []
    embedded = 0
    for it in items:
        data_uri = _image_to_data_uri(it["image_path"])
        if not data_uri:
            continue
        embedded += 1
        ocr = html.escape(it["ocr_text"] or "（无 OCR 文本）")
        app = html.escape(it["app_name"])
        link_html = ""
        if it["link_url"]:
            link_html = (f'<a class="lnk" href="{html.escape(it["link_url"], quote=True)}" '
                         f'target="_blank" rel="noopener">跳转链接 ↗</a>')
        cards_html.append(
            f'<div class="card" data-app="{app}">'
            f'<img src="{data_uri}" alt="{app} 帧{it["frame_index"]}" loading="lazy">'
            f'<div class="cap"><div class="app">{app} · 帧 {it["frame_index"]}</div>'
            f'<div class="ocr">{ocr}</div>'
            f'<div class="meta">{html.escape(it["page_position"])}'
            f' · {html.escape((it["collected_at"] or "")[:16])}</div>'
            f'{link_html}</div></div>'
        )

    buttons = ['<button class="fbtn on" data-f="*">全部</button>']
    for a in apps:
        buttons.append(f'<button class="fbtn" data-f="{html.escape(a)}">{html.escape(a)}</button>')

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>广告图分享画廊 · {generated_at}</title>
<style>
  body {{ margin:0; background:#f5f6f8; font-family:"Microsoft YaHei","PingFang SC",sans-serif; }}
  header {{ background:#1F497D; color:#fff; padding:18px 24px; }}
  header h1 {{ margin:0 0 6px; font-size:20px; }}
  header .sub {{ font-size:12px; opacity:.8; }}
  .filters {{ padding:12px 24px; background:#fff; border-bottom:1px solid #e3e6ea;
              display:flex; flex-wrap:wrap; gap:8px; }}
  .fbtn {{ border:1px solid #c9d2de; background:#fff; border-radius:14px; padding:4px 12px;
           font-size:12px; cursor:pointer; }}
  .fbtn.on {{ background:#1F497D; color:#fff; border-color:#1F497D; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(260px,1fr));
           gap:16px; padding:20px 24px; }}
  .card {{ background:#fff; border-radius:8px; overflow:hidden;
           box-shadow:0 1px 4px rgba(0,0,0,.08); }}
  .card img {{ width:100%; display:block; background:#eee; }}
  .cap {{ padding:10px 12px 12px; }}
  .cap .app {{ font-weight:600; font-size:13px; color:#1F497D; }}
  .cap .ocr {{ font-size:13px; margin-top:6px; line-height:1.5;
               display:-webkit-box; -webkit-line-clamp:3; -webkit-box-orient:vertical;
               overflow:hidden; }}
  .cap .meta {{ font-size:11px; color:#8a93a0; margin-top:6px; }}
  .lnk {{ display:inline-block; margin-top:6px; font-size:12px; color:#1F497D; }}
  footer {{ text-align:center; font-size:11px; color:#8a93a0; padding:16px 0 28px; }}
</style>
</head>
<body>
<header>
  <h1>📢 金融 APP 广告图分享画廊</h1>
  <div class="sub">共 {embedded} 张 · {len(apps)} 个数据源 · 生成于 {generated_at} ·
  app-home-monitor v10.4（仅公开页面素材，内部使用）</div>
</header>
<div class="filters">{''.join(buttons)}</div>
<div class="grid">
{''.join(cards_html)}
</div>
<footer>由 app-home-monitor 自动生成 · 图片抓取自各机构非登录公开页面</footer>
<script>
document.querySelectorAll('.fbtn').forEach(function(btn) {{
  btn.addEventListener('click', function() {{
    document.querySelectorAll('.fbtn').forEach(function(b) {{ b.classList.remove('on'); }});
    btn.classList.add('on');
    var f = btn.dataset.f;
    document.querySelectorAll('.card').forEach(function(c) {{
      c.style.display = (f === '*' || c.dataset.app === f) ? '' : 'none';
    }});
  }});
}});
</script>
</body>
</html>
"""
    with open(output_path, "w", encoding="utf-8") as f:
        f.write(page)
    return {"path": output_path, "count": embedded}


# ============================================================================
# 3. 单图分享卡片
# ============================================================================
def _load_cjk_font(fonts_dir: Optional[str], size: int):
    """优先加载思源字体；找不到逐级降级，最终兜底 PIL 默认字体。"""
    from PIL import ImageFont
    if fonts_dir:
        candidates = [
            "SourceHanSansSC-Bold.otf", "SourceHanSansSC-Regular.otf",
            "SourceHanSansCN-Bold.otf", "SourceHanSansCN-Regular.otf",
        ]
        try:
            names = set(os.listdir(fonts_dir))
        except Exception:
            names = set()
        for cand in candidates:
            if cand in names:
                try:
                    return ImageFont.truetype(os.path.join(fonts_dir, cand), size)
                except Exception:
                    continue
        for name in sorted(names):
            if name.lower().endswith((".otf", ".ttf", ".ttc")):
                try:
                    return ImageFont.truetype(os.path.join(fonts_dir, name), size)
                except Exception:
                    continue
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


def make_share_card(item: Dict, output_path: str, fonts_dir: Optional[str] = None) -> str:
    """合成单张分享卡片：广告图（等比贴入画布）+ 底部信息栏。

    Returns: 卡片 PNG 路径；失败返回 ""（fail-open，不阻断分享批处理）。
    """
    image_path = item.get("image_path", "")
    if not image_path or not os.path.isfile(image_path):
        return ""
    try:
        from PIL import Image, ImageDraw

        img_area_h = CARD_WIDTH  # 图片区 1:1
        canvas = Image.new("RGB", (CARD_WIDTH, img_area_h + CARD_INFO_HEIGHT), (255, 255, 255))
        with Image.open(image_path) as ad:
            ad = ad.convert("RGB")
            ad.thumbnail((CARD_WIDTH, img_area_h), Image.LANCZOS)
            x = (CARD_WIDTH - ad.width) // 2
            y = (img_area_h - ad.height) // 2
            canvas.paste(ad, (x, y))

        draw = ImageDraw.Draw(canvas)
        draw.rectangle([(0, img_area_h), (CARD_WIDTH, img_area_h + 2)], fill=(31, 73, 125))

        font_big = _load_cjk_font(fonts_dir, 34)
        font_small = _load_cjk_font(fonts_dir, 24)

        app_name = item.get("app_name", "") or "未知来源"
        collected = (item.get("collected_at", "") or "")[:19]
        title = f"{app_name}  |  {collected}" if collected else app_name
        draw.text((28, img_area_h + 26), title[:60], fill=(31, 73, 125), font=font_big)

        ocr = (item.get("ocr_text", "") or "").replace("\n", " ")
        if len(ocr) > 70:
            ocr = ocr[:69] + "…"
        draw.text((28, img_area_h + 92), ocr or "（图片广告 · OCR 未提取到文本）",
                  fill=(60, 60, 60), font=font_small)
        draw.text((28, img_area_h + 138), "app-home-monitor · 公开页面素材，仅内部使用",
                  fill=(150, 150, 150), font=font_small)

        os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
        canvas.save(output_path, "PNG")
        return output_path
    except Exception as e:
        print(f"    ⚠️ 分享卡片合成失败（{item.get('app_name')}）: {e}")
        return ""


# ============================================================================
# 综合入口
# ============================================================================
def _parse_formats(formats) -> List[str]:
    """解析 formats 参数：'zip,html' / ['card'] / 'all' → 规范化列表。"""
    if isinstance(formats, str):
        raw = formats.strip().lower()
        parts = [p.strip() for p in raw.split(",") if p.strip()] if "," in raw else [raw]
    else:
        parts = [str(p).strip().lower() for p in (formats or [])]
    out: List[str] = []
    for p in parts:
        if p in ("all", "*"):
            for f in ("zip", "html", "card"):
                if f not in out:
                    out.append(f)
        elif p in ("zip", "html", "card") and p not in out:
            out.append(p)
    return out or ["zip", "html"]


def build_share_pack(results, output_dir: str, formats="zip,html",
                     fonts_dir: Optional[str] = None,
                     base_name: Optional[str] = None) -> Dict:
    """一键生成分享产物。

    Args:
        results: ScrapeResult 列表
        output_dir: 产物输出目录（如 data/share）
        formats: 'zip' / 'html' / 'card' / 'all' 的逗号组合
        fonts_dir: 思源字体目录（卡片中文渲染；缺失降级默认字体）
        base_name: 产物文件名前缀（默认 广告图分享包_时间戳）

    Returns: {"zip": path|None, "html": path|None, "cards": [paths]|None,
              "count": 图片数}；各格式失败单独降级为 None 不影响其他。
    """
    fmts = _parse_formats(formats)
    os.makedirs(output_dir, exist_ok=True)
    if not base_name:
        base_name = f"广告图分享包_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    base_name = _safe_name(base_name)

    out: Dict = {"zip": None, "html": None, "cards": None,
                 "count": len(collect_share_items(results))}

    if "zip" in fmts:
        try:
            r = export_image_zip(results, os.path.join(output_dir, f"{base_name}.zip"))
            out["zip"] = r["path"]
        except Exception as e:
            print(f"  ⚠️ ZIP 分享包生成失败: {e}")

    if "html" in fmts:
        try:
            r = generate_html_gallery(results, os.path.join(output_dir, f"{base_name}.html"))
            out["html"] = r["path"]
        except Exception as e:
            print(f"  ⚠️ HTML 画廊生成失败: {e}")

    if "card" in fmts:
        cards_dir = os.path.join(output_dir, f"{base_name}_卡片")
        paths: List[str] = []
        try:
            for it in collect_share_items(results)[:MAX_CARDS]:
                fname = f"{_safe_name(it['app_name'])}_帧{it['frame_index']}.png"
                p = make_share_card(it, os.path.join(cards_dir, fname), fonts_dir)
                if p:
                    paths.append(p)
        except Exception as e:
            print(f"  ⚠️ 分享卡片生成失败: {e}")
        out["cards"] = paths or None

    return out
