# -*- coding: utf-8 -*-
"""
carousel_extractor.py - 轮播广告图逐帧提取（v7.2 增强）

四种提取策略（按优先级尝试，前一个成功就跳过后续）：
1. 解析轮播组件 DOM/JS 数据源 + 滚动触发 lazy-load → 提取所有帧的图片URL
2. 解析 background-image 背景图（农行等大型门户常用）
3. 兜底：浏览器自动点击轮播指示器/等待自动切换，逐帧截图
4. 最终兜底：截顶部区域

下载每一帧广告图到 data/carousel_images/{APP名}/，并记录页面位置和跳转链接。
后续由 ocr_extractor + vision_verify 提取广告语。

v7.2 改进：
- 滚动加载：先滚动至首屏外触发 lazy-load
- 过滤缩略图：只取尺寸 ≥200x100 的图片
- bg-image 兜底：解析 background-image URL（农行大型门户）
- 滚动后再次 DOM 扫描：避免漏抓lazy图片
"""

import os
import re
import time
import random
import urllib.parse
from datetime import datetime
from typing import Dict, List, Optional, Tuple


# 轮播图常见CSS选择器（按优先级）
CAROUSEL_SELECTORS = [
    ".swiper-slide img",
    ".swiper-slide a img",
    ".banner img",
    ".banner-list img",
    ".carousel img",
    ".carousel-item img",
    ".focus img",
    ".focus-list img",
    "#top_banner img",
    ".slider img",
    ".slide img",
    "[class*='banner'] img",
    "[class*='swiper'] img",
    "[class*='carousel'] img",
    "[class*='slide'] img",
]

# 轮播指示器选择器（用于逐帧切换兜底）
INDICATOR_SELECTORS = [
    ".swiper-pagination-bullet",
    ".swiper-pagination span",
    ".banner-dot",
    ".carousel-indicator",
    ".focus-dot",
    "[class*='pagination'] [class*='bullet']",
    "[class*='indicator']",
    "[class*='dot']",
    # v10.1: 左右箭头指示器（swiper 常见）
    ".swiper-button-next",
    ".swiper-button-prev",
    "[class*='arrow']",
    "[class*='next']",
    "[class*='prev']",
]


# ============================================================================
# v10.1: 轮播扫描/定位 JS 常量 + 纯函数（可单测）
# ============================================================================

# 全页面 background-image 扫描 JS（v10.1 重写）：
# - 去掉 class 前缀限制 → 大尺寸块级元素启发式（宽≥200 高≥100 + 非纯文本）
# - 多 url() 拆分（url(a),url(b) 全取）
# - 伪元素 ::before/::after 分支
# - data-bg / data-background 属性懒加载识别
# - shadow DOM 递归 pierce
# - 顶部限制放宽为页面高度 60%
_CAROUSEL_SCAN_JS = r"""
() => {
    const MIN_W = 200, MIN_H = 100, MAX_BG_FRAMES = 10;
    const result = [];
    const seen = new Set();
    const pageH = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);

    function collectFrom(el) {
        if (result.length >= MAX_BG_FRAMES) return;
        // 1. data-bg / data-background 属性懒加载
        for (const attr of ['data-bg', 'data-background', 'data-image', 'data-img']) {
            const v = (el.getAttribute(attr) || '').trim();
            if (v && !v.startsWith('data:') && !seen.has(v)) {
                seen.add(v);
                const link = el.closest('a');
                result.push({ image_url: v, link_url: link ? link.href : '', source: 'bg-data-attr' });
                return;
            }
        }
        // 2. 元素自身 background-image（多 url 拆分）
        const bg = window.getComputedStyle(el).backgroundImage;
        if (bg && bg !== 'none') {
            const urls = splitBgUrls(bg);
            for (const u of urls) {
                if (result.length >= MAX_BG_FRAMES) return;
                if (u.startsWith('data:') || u.length < 10 || seen.has(u)) continue;
                seen.add(u);
                const link = el.closest('a');
                result.push({ image_url: u, link_url: link ? link.href : '', source: 'bg-image' });
            }
        }
        // 3. 伪元素 ::before / ::after 背景（v10.1：此前完全不可见）
        for (const pseudo of ['::before', '::after']) {
            if (result.length >= MAX_BG_FRAMES) return;
            const pbg = window.getComputedStyle(el, pseudo).backgroundImage;
            if (pbg && pbg !== 'none') {
                const urls = splitBgUrls(pbg);
                for (const u of urls) {
                    if (result.length >= MAX_BG_FRAMES) return;
                    if (u.startsWith('data:') || u.length < 10 || seen.has(u)) continue;
                    seen.add(u);
                    const link = el.closest('a');
                    result.push({ image_url: u, link_url: link ? link.href : '', source: 'bg-pseudo' });
                }
            }
        }
    }

    function splitBgUrls(s) {
        // url(...) 多值拆分（引号/无引号/空格兼容）
        const out = [];
        const re = /url\(\s*["']?([^"')]+)["']?\s*\)/g;
        let m;
        while ((m = re.exec(s)) !== null) {
            const u = m[1].trim();
            if (u && !u.startsWith('data:')) out.push(u);
        }
        return out;
    }

    function walkShadow(root) {
        // 主文档 + shadow DOM 递归遍历
        const all = root.querySelectorAll('*');
        const limit = Math.min(all.length, 2000);  // 性能上限
        for (let i = 0; i < limit; i++) {
            const el = all[i];
            const rect = el.getBoundingClientRect();
            // 尺寸启发式 + 顶部 60% 页面区域
            if (rect.width < MIN_W || rect.height < MIN_H) continue;
            if (rect.top > pageH * 0.6) continue;
            // 非纯文本节点（文本很多说明是正文区，跳过）
            const txt = (el.innerText || '').trim();
            if (txt.length > 120 && el.querySelectorAll('img').length === 0) continue;
            collectFrom(el);
            if (result.length >= MAX_BG_FRAMES) break;
        }
        // shadow root 递归
        for (let i = 0; i < limit; i++) {
            const el = all[i];
            if (el.shadowRoot) walkShadow(el.shadowRoot);
            if (result.length >= MAX_BG_FRAMES) break;
        }
    }

    walkShadow(document);
    return result;
}
"""

# 轮播容器精确定位 JS（v10.1：截图 clip 不再整页 400px）
_CAROUSEL_BOX_JS = r"""
() => {
    const sels = ['.swiper', '.banner', '.carousel', '.focus',
                  '[class*=banner]', '[class*=swiper]', '[class*=carousel]',
                  '[class*=slide]', '[class*=focus]', '.hero', '.top-ad'];
    for (const s of sels) {
        const el = document.querySelector(s);
        if (!el) continue;
        const r = el.getBoundingClientRect();
        if (r.width >= 200 && r.height >= 60 && r.top >= 0 && r.top < window.innerHeight) {
            return {x: r.x, y: r.y, width: r.width, height: r.height};
        }
    }
    return null;
}
"""

# JS 触发 swiper 下一帧（v10.1：指示器不可点时兜底）
_SWIPER_NEXT_JS = r"""
() => {
    try {
        if (window.swiper && typeof window.swiper.slideNext === 'function') {
            window.swiper.slideNext(); return true;
        }
        if (window.Swiper) {
            const inst = document.querySelector('.swiper');
            if (inst && inst.swiper && typeof inst.swiper.slideNext === 'function') {
                inst.swiper.slideNext(); return true;
            }
        }
        // 常见 swiper 实例命名
        for (const k of ['mySwiper', 'bannerSwiper', 'focusSwiper', 'homeSwiper']) {
            if (window[k] && typeof window[k].slideNext === 'function') {
                window[k].slideNext(); return true;
            }
        }
    } catch (e) {}
    return false;
}
"""


def _pick_srcset_best(srcset: str, page_url: str = "") -> str:
    """v10.4: 从 srcset 属性挑选分辨率最高的候选图 URL（纯函数，可单测）。

    响应式站点轮播只写 srcset/data-srcset 不写 src，此前整帧漏。
    - `w` 描述符按像素宽度比较（如 1080w > 640w）
    - `x` 描述符按密度×1000 比较（2x 优先于 1x；与 w 候选混排时近似可比）
    - data: URI 过滤；相对/协议相对 URL 按 page_url 补全

    Returns: 最优候选绝对 URL；解析不到返回 ""。
    """
    if not srcset:
        return ""
    best_url, best_score = "", -1.0
    for part in srcset.split(","):
        tokens = part.strip().split()
        if not tokens:
            continue
        url = tokens[0].strip()
        if not url or url.startswith("data:"):
            continue
        score = 1.0
        for tok in tokens[1:]:
            m = re.fullmatch(r"(\d+(?:\.\d+)?)w", tok)
            if m:
                score = float(m.group(1))
                break
            m2 = re.fullmatch(r"(\d+(?:\.\d+)?)x", tok)
            if m2:
                score = float(m2.group(1)) * 1000.0
                break
        if score > best_score:
            best_score, best_url = score, url
    if not best_url:
        return ""
    # URL 补全（与 DOM src 同规则）
    if best_url.startswith("//"):
        return "https:" + best_url
    if best_url.startswith("/") and page_url:
        base = urllib.parse.urlparse(page_url)
        return f"{base.scheme}://{base.netloc}{best_url}"
    if not best_url.startswith(("http://", "https://")) and page_url:
        try:
            return urllib.parse.urljoin(page_url, best_url)
        except Exception:
            return best_url
    return best_url


# v10.4: 签名 URL 特征——带任意一个即不可动 query（改参数直接 403）
_SIGNED_QUERY_HINTS = ("sign", "token", "auth", "nonce", "secret", "expire", "ak=", "wssecret")

# v10.4: 明确的 CDN 缩放/压缩参数键（阿里云 OSS / 腾讯云 / 七牛 / 通用）
_CDN_RESIZE_QUERY_KEYS = {
    "x-oss-process", "imagemogr2", "imageview2", "imageview",
    "thumbnail", "quality", "zoom", "rwd", "vwd",
    "w", "h", "width", "height", "size",
}


def upgrade_image_url(url: str) -> str:
    """v10.4: 尝试把 CDN 缩放过的广告图 URL 还原为高清原图（纯函数，可单测）。

    金融 APP 轮播图常被 CDN 压缩（?x-oss-process=image/resize,w_640 等），
    OCR 识别率与分享观感都受损。本函数剥离明确的缩放/压缩 query 参数：
    - 签名 URL（含 sign/token/auth/expires 等）一律不动——动参数必 403
    - 无 query 或非 http(s) 原样返回
    - 非缩放类参数（埋点/版本等）保留

    Returns: 高清候选 URL（可能与原 URL 相同）。
    """
    if not url or not isinstance(url, str) or "?" not in url:
        return url or ""
    if not url.startswith(("http://", "https://")):
        return url
    base, _, query = url.partition("?")
    try:
        pairs = urllib.parse.parse_qsl(query, keep_blank_values=True)
    except Exception:
        return url
    if not pairs:
        return url
    low_query = query.lower()
    if any(h in low_query for h in _SIGNED_QUERY_HINTS):
        return url  # 签名 URL 不碰
    kept, removed = [], False
    for k, v in pairs:
        kl = k.lower()
        if kl in _CDN_RESIZE_QUERY_KEYS or kl.startswith(("x-oss-process", "imagemogr", "imageview")):
            removed = True
            continue
        kept.append((k, v))
    if not removed:
        return url
    if kept:
        return base + "?" + urllib.parse.urlencode(kept)
    return base


def _split_bg_urls(bg_style_str: str) -> List[str]:
    """v10.1: 拆分 CSS background 样式的多 url() 值（纯函数，可单测）。

    'url(a.jpg), url(b.jpg) linear-gradient(...)' → ['a.jpg', 'b.jpg']
    data: URI 与关键字过滤。
    """
    if not bg_style_str:
        return []
    urls = []
    for m in re.finditer(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", bg_style_str, re.IGNORECASE):
        u = m.group(1).strip()
        if u and not u.startswith("data:"):
            urls.append(u)
    return urls


def _dhash_image(image_path: str, hash_size: int = 8) -> str:
    """v10.1: 图片感知哈希（dHash，灰度差分）— 用于帧级内容去重。

    返回 hex 字符串；读取失败返回空串（fail-open 不去重）。
    """
    try:
        from PIL import Image
        with Image.open(image_path) as img:
            img = img.convert("L").resize((hash_size + 1, hash_size), Image.LANCZOS)
            # v10.3: 兼容 Pillow 14 移除 getdata（先用新 API get_flattened_data）
            getter = getattr(img, "get_flattened_data", None) or img.getdata
            pixels = list(getter())
        bits = []
        for row in range(hash_size):
            for col in range(hash_size):
                left = pixels[row * (hash_size + 1) + col]
                right = pixels[row * (hash_size + 1) + col + 1]
                bits.append("1" if left > right else "0")
        return "".join(bits)
    except Exception:
        return ""


def _hamming_distance(a: str, b: str) -> int:
    """两个 dHash 字符串的汉明距离。"""
    if not a or not b or len(a) != len(b):
        return 64
    return sum(1 for x, y in zip(a, b) if x != y)


def _dedup_frames_by_dhash(frames: List[Dict], max_distance: int = 4) -> List[Dict]:
    """v10.1: 帧级内容去重（dHash 汉明距离 ≤ max_distance 视为同一素材）。

    同素材变体/多页重复/截图重复帧剔除，保护 30 帧上限、省 OCR/vision 费用。
    """
    kept: List[Dict] = []
    kept_hashes: List[str] = []
    for f in frames:
        path = f.get("image_path", "") or ""
        if not path or not os.path.isfile(path):
            kept.append(f)  # 无图帧保留（无内容可比）
            continue
        h = _dhash_image(path)
        if not h:
            kept.append(f)
            continue
        if any(_hamming_distance(h, kh) <= max_distance for kh in kept_hashes):
            continue  # 与已保留帧内容重复
        kept_hashes.append(h)
        kept.append(f)
    return kept


# ===== v7.2 新增：滚动触发 lazy-load + 尺寸过滤 =====
SCROLL_STEP = 400  # 每次滚动 px
SCROLL_MAX = 4000  # 最大滚动距离
SCROLL_PAUSE = 0.4  # 每步停留秒

# 图片最小尺寸（宽×高），低于此值的视为缩略图/图标
MIN_IMG_WIDTH = 200
MIN_IMG_HEIGHT = 100


def _wait_swiper_stable(page, max_wait: float = 6.0, samples: int = 3):
    """v10.1: 等待 JS 动态渲染的 swiper 帧数稳定。

    IntersectionObserver 懒渲染/虚拟列表的 swiper 首屏 slide 数量会逐渐增长，
    连续 samples 次采样数量一致才认为稳定（最多等 max_wait 秒）。
    """
    try:
        elapsed = 0.0
        counts = []
        while elapsed < max_wait:
            try:
                n = page.evaluate(
                    "() => document.querySelectorAll("
                    "'.swiper-slide, [class*=swiper] [class*=slide], [class*=banner] li, .focus li').length")
            except Exception:
                return
            counts.append(n)
            if len(counts) >= samples and len(set(counts[-samples:])) == 1:
                return  # 连续 3 次采样一致 → 稳定
            page.wait_for_timeout(800)
            elapsed += 0.8
    except Exception:
        pass


def _autoplay_burst_shots(page, output_dir: str, max_shots: int = 8,
                          interval: float = 2.0) -> List[Dict]:
    """v10.1: canvas/自动轮播连拍 — 无指示器或点击无效时按固定间隔截取轮播区。

    捕获 autoplay 自动切换的每一帧，字节级去重（同一画面不重复存）。

    Returns: [{"image_path", "frame_index"}, ...]
    """
    frames = []
    os.makedirs(output_dir, exist_ok=True)
    try:
        box = page.evaluate(_CAROUSEL_BOX_JS)
    except Exception:
        box = None

    def _clip():
        if box:
            return box
        return {"x": 0, "y": 0, "width": page.viewport_size["width"], "height": 400}

    prev_bytes = None
    for i in range(max_shots):
        try:
            shot = page.screenshot(clip=_clip())
            if prev_bytes is not None and shot == prev_bytes:
                # 画面未变化（可能已到最后一帧/未轮播），跳过
                page.wait_for_timeout(int(interval * 1000))
                continue
            prev_bytes = shot
            ts = datetime.now().strftime("%H%M%S")
            path = os.path.join(output_dir, f"burst_{i+1}_{ts}.png")
            with open(path, "wb") as f:
                f.write(shot)
            frames.append({"image_path": path, "frame_index": i + 1})
            print(f"    连拍第 {i+1} 帧: {os.path.basename(path)}")
            if len(frames) >= max_shots:
                break
            page.wait_for_timeout(int(interval * 1000))
        except Exception as e:
            print(f"    连拍第 {i+1} 帧失败: {e}")
            break
    return frames


def _trigger_lazy_load(page) -> int:
    """滚动页面触发懒加载图片，返回滚动的步数

    v7.2 修复：金融 APP 首页大量使用 lazy-load：
      - 农行首页的 banner img visible=False
      - 招行 banner img 是 mainbanner-error.jpg 占位，等 IntersectionObserver
        触发后才换 src（但 Playwright headless 下 IO 不一定触发）

    三层触发机制：
      1. window.scrollTo 滚动（触发 scroll 事件）
      2. 强制每张 [class*=banner] img 滚入视口
      3. JS 强制把 data-src / data-original 拷到 src（兼容懒加载插件）
    """
    try:
        # Layer 1: 标准滚动
        for y in range(0, SCROLL_MAX, SCROLL_STEP):
            page.evaluate(f"window.scrollTo(0, {y})")
            page.wait_for_timeout(int(SCROLL_PAUSE * 1000))

        # Layer 2: 强制元素滚入视口（确保 IO 触发）
        try:
            banner_imgs = page.query_selector_all(
                "[class*=banner] img, [class*=focus] img, [class*=swiper] img"
            )
            for img in banner_imgs:
                try:
                    img.scroll_into_view_if_needed(timeout=1000)
                except Exception:
                    pass
            page.wait_for_timeout(800)
        except Exception:
            pass

        # Layer 3: JS 强制同步 data-src → src（即便 IO 没触发，也能拿到真实 URL）
        try:
            page.evaluate("""() => {
                const imgs = document.querySelectorAll('img[data-src], img[data-original], img[data-lazy], img[data-lazyload], img[data-srcset]');
                let count = 0;
                for (const img of imgs) {
                    const realSrc = img.dataset.src || img.dataset.original || img.dataset.lazy || img.dataset.lazyload;
                    if (realSrc && (!img.src || img.src.startsWith('data:') || img.naturalWidth < 100)) {
                        img.src = realSrc;
                        count++;
                    }
                    // v10.4: img[data-srcset] 同步——响应式轮播只写 data-srcset 时此前拿不到
                    const realSrcset = img.dataset.srcset;
                    if (realSrcset && !img.srcset) {
                        img.srcset = realSrcset;
                        count++;
                    }
                }
                // Also handle <source> in <picture> elements
                const sources = document.querySelectorAll('picture source[data-srcset], source[data-src]');
                for (const src of sources) {
                    const realSrcset = src.dataset.srcset || src.dataset.src;
                    if (realSrcset && !src.srcset) {
                        src.srcset = realSrcset;
                        count++;
                    }
                }
                // Dispatch load events to trigger any listeners
                const allImgs = document.querySelectorAll('img[src]');
                for (const img of allImgs) {
                    if (img.complete && img.naturalWidth > 0) {
                        img.dispatchEvent(new Event('load', {bubbles: true}));
                    }
                }
                return count;
            }""")
            page.wait_for_timeout(500)
        except Exception:
            pass

        # 滚回顶部
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(300)
        return SCROLL_MAX
    except Exception as e:
        print(f"    ⚠️ 滚动触发 lazy-load 异常: {e}")
        return 0


def _normalize_image_url(url: str) -> str:
    """归一化图片 URL 用于去重（v7.5-20 新增）

    BUG FIX(v7.5-20): 去重曾是 URL 全字符串比对，而 CDN 普遍带版本/时间戳参数
    （banner.jpg?v=1 与 banner.jpg?v=2、?t=1690000000），同一张图会被当成多帧：
    重复下载、重复 OCR、还提前吃满 30 帧上限把真轮播图挤掉。
    这里去掉 query / fragment，并统一协议与末尾斜杠后再比。
    """
    if not url:
        return ""
    try:
        parsed = urllib.parse.urlsplit(url.strip())
        # 协议无关（http/https/协议相对 视为同一张图）
        netloc = parsed.netloc.lower()
        path = parsed.path.rstrip("/")
        return f"{netloc}{path}" if netloc else path
    except Exception:
        return url.strip()


def _filter_decorative(img_url: str, el) -> bool:
    """过滤装饰小图（缩略图、图标）

    v7.2：农行首页含 174x130 公告缩略图、30x30 个人网银图标，
    这些不是轮播图。最低尺寸应≥200x100。
    """
    try:
        # 优先用 naturalWidth/naturalHeight（图片真实尺寸）
        nw = el.evaluate("e => e.naturalWidth || e.width")
        nh = el.evaluate("e => e.naturalHeight || e.height")
    except Exception:
        # BUG FIX(v7.5-5): 曾 return True（取不到尺寸就当装饰图丢掉）。但取不到尺寸
        # 最常见的原因是 _trigger_lazy_load 滚动后元素 detach / JS 上下文失效 ——
        # 一次偶发失败会把整页真实轮播帧清空。改为 fail-open：拿不准就保留。
        return False
    if nw < MIN_IMG_WIDTH or nh < MIN_IMG_HEIGHT:
        return True
    # 过滤 URL 关键词（明确的缩略图/图标）
    url_lower = img_url.lower()
    if any(kw in url_lower for kw in ["thumbnail", "thumb_", "_thumb",
                                       "icon", "logo_", "_logo",
                                       "avatar", "sprite"]):
        return True
    return False


def _find_carousel_images(page, app_config) -> Tuple[List[Dict], str]:
    """从DOM提取轮播图片URL列表（v7.2 + 重试兜底）

    v7.2 改进：
      1. 滚动触发 lazy-load 后再扫描（修农行等首屏不可见的图）
      2. 过滤装饰小图（缩略图/图标）
      3. 同时扫描 img 标签和 background-image 背景图
      4. 第一次拿到 0 帧时重试（应对反爬触发的网络波动）

    Returns:
        (frames_info, position_desc)
        frames_info: [{"image_url": str, "link_url": str, "source": str}, ...]
        position_desc: 轮播在页面中的位置描述
    """
    frames, position_desc = _find_carousel_images_robust(page, app_config)

    # v7.2 重试兜底：第一次拿到 0 帧时，等 1s 再试一次
    # 应对：scraper 流程触发的页面状态波动（full_page 截图 + networkidle 时序差异）
    if len(frames) == 0:
        try:
            # v10.3 清理: 复用顶部 import 的 time（此前复制粘贴遗留 import time as _time）
            time.sleep(1.5)
            # 把页面滚回顶部再扫一次（让 [class*=banner] img 重新可见）
            page.evaluate("window.scrollTo(0, 0)")
            time.sleep(0.5)
            frames_retry, position_desc = _find_carousel_images_robust(page, app_config, skip_lazy_load=True)
            if len(frames_retry) > 0:
                print(f"    策略1重试: 第二次扫描拿到 {len(frames_retry)} 帧")
                frames = frames_retry
        except Exception as e:
            print(f"    ⚠️ 重试扫描异常: {e}")

    # v7.4 BUG FIX: 之前硬截到 10 帧，导致 banner 超过 10 张的站点（如天天基金、招行）
    # 会丢失尾帧。提到 30 张软上限（极端长轮播可在 .pages 列表里分多次爬取）。
    if len(frames) > 30:
        frames = frames[:30]

    return frames, position_desc


def _find_carousel_images_robust(page, app_config, skip_lazy_load: bool = False) -> Tuple[List[Dict], str]:
    """v7.2 内部实现：实际 DOM 扫描逻辑

    Args:
        skip_lazy_load: v7.4 - 重试时跳过已执行的 lazy-load 触发

    Returns:
        (frames, position_desc)
    """
    frames = []
    position_desc = "顶部轮播区"

    # v7.2: 先滚动触发 lazy-load（修农行等首屏不可见的图）
    if not skip_lazy_load:
        _trigger_lazy_load(page)

    # v10.1: 等待 JS 动态 swiper 渲染稳定（slide 数量 3 次采样一致）
    _wait_swiper_stable(page)

    # 优先用app_config中的选择器
    selectors_to_try = []
    if app_config.carousel_selector:
        for s in app_config.carousel_selector.split(","):
            s = s.strip()
            if s:
                selectors_to_try.append(s)
    selectors_to_try.extend(CAROUSEL_SELECTORS)

    used_selector = None
    for sel in selectors_to_try:
        try:
            elements = page.query_selector_all(sel)
            if not elements:
                continue
            for el in elements:
                # v10.3 修复: 每个元素先清空 img_url——此前若 get_attribute 中途
                # 抛异常（元素 detach），img_url 残留上一张图的 URL 导致串图
                img_url = ""
                for attr in ["src", "data-src", "data-original", "data-lazy"]:
                    img_url = el.get_attribute(attr) or ""
                    if img_url and not img_url.startswith("data:"):
                        break

                # v10.4: srcset/data-srcset 高清候选——响应式站点只写 srcset 时
                # 此前整帧漏；srcset 最大候选通常 ≥ src 分辨率，优先采用
                try:
                    srcset = el.get_attribute("srcset") or el.get_attribute("data-srcset") or ""
                    if srcset:
                        best = _pick_srcset_best(srcset, page.url)
                        if best:
                            img_url = best
                except Exception:
                    pass

                if not img_url:
                    continue

                # 过滤掉占位图/空图（很小的或base64）
                if img_url.startswith("data:"):
                    continue
                if len(img_url) < 10:
                    continue

                # v7.2 过滤：装饰小图（缩略图、图标）
                if _filter_decorative(img_url, el):
                    continue

                # 获取跳转链接（父级a标签的href）
                link_url = ""
                try:
                    parent_a = el.evaluate(
                        "el => { let p = el.closest('a'); return p ? p.href : ''; }"
                    )
                    link_url = parent_a or ""
                except Exception:
                    pass

                # URL补全
                if img_url.startswith("//"):
                    img_url = "https:" + img_url
                elif img_url.startswith("/"):
                    base = urllib.parse.urlparse(page.url)
                    img_url = f"{base.scheme}://{base.netloc}{img_url}"

                # 去重（v7.5-20：按归一化 URL 比对，见 _normalize_image_url）
                if not any(_normalize_image_url(f["image_url"]) == _normalize_image_url(img_url)
                           for f in frames):
                    frames.append({"image_url": img_url, "link_url": link_url,
                                   "source": "img"})

            if len(frames) >= 2:
                used_selector = sel
                break

        except Exception:
            continue

    # v10.1 重写：策略1b - 全页面 background-image 扫描
    # （大尺寸块级启发式 + 多 url 拆分 + 伪元素 + data-bg 懒加载 + shadow DOM + 60% 高度）
    if len(frames) < 2:
        try:
            bg_frames = page.evaluate(_CAROUSEL_SCAN_JS)
            for bf in bg_frames or []:
                if not any(_normalize_image_url(f["image_url"]) == _normalize_image_url(bf["image_url"])
                           for f in frames):
                    frames.append(bf)
            if bg_frames:
                print(f"    策略1b: 从 background-image 提取到 {len(bg_frames)} 帧"
                      f"（含伪元素/多url/data-bg）")
        except Exception as e:
            print(f"    ⚠️ bg-image 扫描异常: {e}")

    # v10.1: iframe 内轮播扫描（此前完全不可见）
    if len(frames) < 2:
        try:
            for fr in page.frames[1:6]:  # 跳过主 frame
                try:
                    ifr_frames = fr.evaluate(_CAROUSEL_SCAN_JS)
                except Exception:
                    continue
                for bf in ifr_frames or []:
                    if not any(_normalize_image_url(f["image_url"]) == _normalize_image_url(bf["image_url"])
                               for f in frames):
                        frames.append(bf)
                if len(frames) >= 2:
                    print(f"    v10.1: iframe 内轮播提取到 {len(frames)} 帧")
                    break
        except Exception:
            pass

    # 位置描述
    if used_selector:
        s = used_selector.lower()
        if "banner" in s or "focus" in s or "top" in s:
            position_desc = "顶部轮播广告区"
        elif "swiper" in s:
            position_desc = "轮播组件区"

    # v7.4 BUG FIX: 之前硬截到 10 帧，导致 banner 超过 10 张的站点（如天天基金、招行）
    # 会丢失尾帧。提到 30 张软上限（极端长轮播可在 .pages 列表里分多次爬取）。
    if len(frames) > 30:
        frames = frames[:30]

    return frames, position_desc


def _download_image(url: str, context, output_path: str, referer: str = "", max_retries: int = 3) -> bool:
    """通过浏览器context下载图片（复用session，带referer，v9.1 增强重试+诊断）

    v10 增强：
    - 超大图片（>5MB）跳过（防内存/磁盘膨胀）
    - webp 下载后自动转 PNG（保证 OCR/Word 兼容）
    """
    import time as _time

    if not url or not url.startswith(('http://', 'https://')):
        print(f"    ⚠️ 无效图片URL: {url[:80] if url else '(空)'}")
        return False

    for attempt in range(max_retries + 1):
        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) "
                              "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 "
                              "Mobile/15E148 Safari/604.1",
                "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
                "Accept-Encoding": "gzip, deflate, br",
                "Cache-Control": "no-cache",
            }
            if referer:
                headers["Referer"] = referer

            resp = context.request.get(url, headers=headers, timeout=30000)  # 增加超时到30秒

            if resp.ok:
                body = resp.body()
                # v10: 超大图片跳过
                if len(body) > 5 * 1024 * 1024:
                    print(f"    ⚠️ 图片过大({len(body)//1024}KB) 跳过: {url[:60]}")
                    return False
                # 验证图片大小和内容
                if len(body) < 100:
                    if attempt < max_retries:
                        print(f"    ⚠️ 图片太小({len(body)}字节)，重试 {attempt+1}/{max_retries}")
                        _time.sleep(2)
                        continue
                    else:
                        print(f"    ⚠️ 图片太小({len(body)}字节)，可能为空白图")
                        # 仍然保存，让后续处理决定
                        with open(output_path, "wb") as f:
                            f.write(body)
                        return True

                # 检查是否是有效图片（检查文件头）
                # v10.3 修复: 此前 body[:8] 对比 4 字节 JPEG/6 字节 GIF 常量永不相等
                # → JPEG/GIF 每帧都误判"不是有效图片"，白耗 max_retries 次重试下载
                # （每次重试重新拉全图 + sleep 2s，JPEG 帧带宽×3）且日志误导。
                # 改用 scraper.sniff_image_format 统一嗅检（覆盖 JPEG 全变体/GIF/WEBP/BMP/AVIF）
                from scraper import sniff_image_format
                img_fmt = sniff_image_format(body)
                if img_fmt:
                    # v10: webp（RIFF....WEBP）自动转 PNG，保证 OCR/Word 兼容
                    # v10.4: avif 同理（Pillow 支持时转 PNG，不支持则原样保存）
                    if img_fmt in ("webp", "avif"):
                        png_path = _convert_webp_to_png(body, output_path)
                        if png_path:
                            return True
                        # 转换失败则原样保存
                        with open(output_path, "wb") as f:
                            f.write(body)
                        return True
                    with open(output_path, "wb") as f:
                        f.write(body)
                    return True
                else:
                    # 可能是错误页面或其他非图片内容
                    if attempt < max_retries:
                        print(f"    ⚠️ 响应不是有效图片(头部: {body[:20]!r})，重试 {attempt+1}/{max_retries}")
                        _time.sleep(2)
                        continue
                    else:
                        # 最后一次尝试，仍然保存
                        print(f"    ⚠️ 响应可能不是图片，但仍然保存")
                        with open(output_path, "wb") as f:
                            f.write(body)
                        return True
            else:
                if attempt < max_retries:
                    print(f"    ⚠️ 图片下载 HTTP {resp.status}，重试 {attempt+1}/{max_retries}")
                    _time.sleep(2 + attempt)
                    continue
                print(f"    ❌ 图片下载失败 HTTP {resp.status}: {url[:80]}")
                return False

        except Exception as e:
            if attempt < max_retries:
                print(f"    ⚠️ 图片下载异常: {str(e)[:50]}，重试 {attempt+1}/{max_retries}")
                _time.sleep(2 + attempt)
                continue
            print(f"    ❌ 图片下载最终失败: {e}")
            return False
    return False


def _convert_webp_to_png(body: bytes, output_path: str) -> str:
    """v10: webp 字节转 PNG（Pillow），保证 OCR 兼容。失败返回空串。

    v10.4: 同样用于 avif（Pillow 编译带 AVIF 支持时可解；否则异常→返回空串，
    调用方降级为原样保存）。
    """
    try:
        from PIL import Image
        import io
        img = Image.open(io.BytesIO(body))
        img = img.convert("RGB")
        png_path = os.path.splitext(output_path)[0] + ".png"
        img.save(png_path, "PNG")
        return png_path
    except Exception:
        return ""


def _guess_extension(url: str, content_type: str = "") -> str:
    """根据URL或content-type猜测图片扩展名"""
    ct_map = {
        "image/jpeg": ".jpg", "image/jpg": ".jpg",
        "image/png": ".png", "image/gif": ".gif",
        "image/webp": ".webp", "image/bmp": ".bmp",
    }
    if content_type in ct_map:
        return ct_map[content_type]
    for ext in [".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"]:
        if ext in url.lower():
            return ext
    return ".png"  # 默认


def _fallback_screenshot_frames(page, output_dir: str, max_frames: int = 15) -> List[Dict]:
    """兜底：浏览器逐帧截图（点击指示器切换轮播）

    Returns:
        [{"image_path": str, "frame_index": int}, ...]
    """
    frames = []
    os.makedirs(output_dir, exist_ok=True)

    # 查找指示器
    indicator = None
    for sel in INDICATOR_SELECTORS:
        try:
            dots = page.query_selector_all(sel)
            if len(dots) >= 2:
                indicator = (sel, dots)
                break
        except Exception:
            continue

    if not indicator:
        print("    兜底截图：未找到轮播指示器")
        # v10.1: 先 JS 精确定位轮播容器（不再整页 400px 噪声）
        box = None
        try:
            box = page.evaluate(_CAROUSEL_BOX_JS)
        except Exception:
            pass
        if box:
            print(f"    已定位轮播容器 {box['width']:.0f}x{box['height']:.0f}，"
                  f"尝试 JS slideNext 逐帧 + 自动连拍")
            # v10.1: 尝试 JS 触发 swiper.slideNext() 逐帧截图
            for i in range(min(max_frames, 6)):
                try:
                    path = os.path.join(output_dir, f"frame_{i+1}_{datetime.now().strftime('%H%M%S')}.png")
                    page.screenshot(path=path, clip=box)
                    frames.append({"image_path": path, "frame_index": i + 1})
                    # JS 触发下一帧
                    moved = page.evaluate(_SWIPER_NEXT_JS)
                    if not moved:
                        break  # 无 swiper 实例可驱动，转连拍
                    time.sleep(random.uniform(0.8, 1.4))
                except Exception as e:
                    print(f"    第 {i+1} 帧截图失败: {e}")
                    break
            # v10.1: canvas/自动轮播连拍兜底（捕获 autoplay 切换帧）
            if len(frames) < 3:
                burst = _autoplay_burst_shots(page, output_dir, max_shots=8, interval=2.0)
                start_idx = len(frames) + 1
                for bf in burst:
                    bf["frame_index"] = start_idx
                    frames.append(bf)
                    start_idx += 1
        else:
            print("    未定位到轮播容器，截顶部区域 1 帧")
            path = os.path.join(output_dir, f"frame_1_{datetime.now().strftime('%H%M%S')}.png")
            try:
                # 截取页面顶部区域（轮播通常在顶部）
                page.screenshot(path=path, clip={"x": 0, "y": 0, "width": page.viewport_size["width"], "height": 400})
                frames.append({"image_path": path, "frame_index": 1})
            except Exception as e:
                print(f"    截图失败: {e}")
        return frames

    sel, dots = indicator
    print(f"    兜底截图：找到 {len(dots)} 个指示器，逐帧截图")

    for i, dot in enumerate(dots[:max_frames]):
        try:
            # v10: 拟人化 — 先滚动到可见，随机延时 0.8-1.6s
            try:
                dot.scroll_into_view_if_needed(timeout=2000)
            except Exception:
                pass
            dot.click(timeout=3000)
            time.sleep(random.uniform(0.8, 1.6))  # 等待切换动画

            # v10: 点击有效性验证 — 截取轮播区参考帧，与点击前对比，
            # 未变化则重试点击一次（点击无效时不再截到重复帧）
            box = None
            try:
                box = dot.evaluate("""
                    () => {
                        let carousel = document.querySelector('.swiper, .banner, .carousel, .focus, [class*=banner], [class*=swiper]');
                        if (carousel) {
                            let r = carousel.getBoundingClientRect();
                            return {x: r.x, y: r.y, width: r.width, height: r.height};
                        }
                        return null;
                    }
                """)
            except Exception:
                pass

            def _capture_region_bytes():
                try:
                    if box:
                        shot = page.screenshot(clip=box)
                    else:
                        shot = page.screenshot(
                            clip={"x": 0, "y": 0,
                                  "width": page.viewport_size["width"], "height": 400})
                    return shot
                except Exception:
                    return None

            before = _capture_region_bytes()
            after = _capture_region_bytes()
            if before and after and before == after:
                # 内容未变化：可能是点击无效（指示器不可点/动画未触发），重试一次
                try:
                    dot.click(timeout=3000, force=True)
                    time.sleep(random.uniform(1.0, 1.8))
                except Exception:
                    pass

            path = os.path.join(output_dir, f"frame_{i+1}_{datetime.now().strftime('%H%M%S')}.png")
            # 截取轮播区域
            try:
                if box:
                    page.screenshot(path=path, clip=box)
                else:
                    page.screenshot(path=path, clip={"x": 0, "y": 0, "width": page.viewport_size["width"], "height": 400})
            except Exception:
                page.screenshot(path=path, clip={"x": 0, "y": 0, "width": page.viewport_size["width"], "height": 400})

            frames.append({"image_path": path, "frame_index": i + 1})
            print(f"    截图第 {i+1} 帧: {os.path.basename(path)}")
        except Exception as e:
            print(f"    第 {i+1} 帧截图失败: {e}")

    return frames


def extract_carousel_frames(page, app_config, output_dir: str, context=None) -> List:
    """提取轮播广告图所有帧

    Args:
        page: Playwright Page 对象
        app_config: AppConfig 配置
        output_dir: 图片保存目录
        context: Playwright BrowserContext（用于图片下载）

    Returns:
        CarouselFrame 列表（延迟导入scraper.CarouselFrame避免循环依赖）
    """
    # 延迟导入避免循环依赖
    from scraper import CarouselFrame

    os.makedirs(output_dir, exist_ok=True)
    referer = page.url
    frames_result = []

    # 不可爬的APP直接返回空
    if app_config.scrapable == "none":
        return frames_result

    # 策略1：从DOM提取轮播图片URL
    frames_info, position_desc = _find_carousel_images(page, app_config)

    if frames_info:
        print(f"    策略1：从DOM提取到 {len(frames_info)} 帧轮播图URL")
        # v10: 并发下载（ThreadPoolExecutor，默认 4 线程；Playwright APIRequestContext 线程安全）
        download_results: Dict[int, Tuple[str, str, bool]] = {}
        if context and frames_info:
            from concurrent.futures import ThreadPoolExecutor, as_completed
            workers = min(4, len(frames_info))

            def _dl_one(idx: int, info: Dict) -> Tuple[int, str, str, bool]:
                img_url = info["image_url"]
                ext = _guess_extension(img_url)
                img_path = os.path.join(output_dir, f"frame_{idx+1}{ext}")
                # v10.4: 高清原图升级——先试剥离 CDN 缩放参数的 URL（1 次快试），
                # 失败/签名 URL 回落原始 URL 正常重试链
                highres = upgrade_image_url(img_url)
                used_url = img_url
                ok = False
                if highres and highres != img_url:
                    ok = _download_image(highres, context, img_path,
                                         referer=referer, max_retries=1)
                    if ok:
                        used_url = highres
                if not ok:
                    ok = _download_image(img_url, context, img_path, referer=referer)
                    used_url = img_url
                return idx, used_url, img_path, ok

            with ThreadPoolExecutor(max_workers=workers) as ex:
                futures = [ex.submit(_dl_one, i, info) for i, info in enumerate(frames_info)]
                for fut in as_completed(futures):
                    try:
                        i, u, p, ok = fut.result()
                        download_results[i] = (u, p, ok)
                    except Exception:
                        pass

        for i, info in enumerate(frames_info):
            img_url = info["image_url"]
            link_url = info["link_url"]
            if i in download_results:
                # v10.4: image_url 记录实际下载成功的 URL（高清升级版或原始版），
                # 保证后续失败帧重试通道拿到的是可用地址
                img_url, img_path, ok = download_results[i]
            else:
                ext = _guess_extension(img_url)
                img_path = os.path.join(output_dir, f"frame_{i+1}{ext}")
                ok = False

            if ok:
                frames_result.append(CarouselFrame(
                    frame_index=i + 1,
                    image_path=img_path,
                    image_url=img_url,
                    page_position=position_desc,
                    link_url=link_url,
                ))
            else:
                # 下载失败，记录URL但无本地图片（image_url 保留供重试）
                frames_result.append(CarouselFrame(
                    frame_index=i + 1,
                    image_path="",
                    image_url=img_url,
                    page_position=position_desc,
                    link_url=link_url,
                ))

    # 策略2：兜底逐帧截图（如果策略1没提取到足够帧）
    if len(frames_result) < 2:
        print(f"    策略1仅得到 {len(frames_result)} 帧，启用兜底逐帧截图")
        screenshot_frames = _fallback_screenshot_frames(page, output_dir)
        # v10: 统一编号 — 截图帧从 len(frames_result)+1 续编，消除与 DOM 帧的 frame_index 冲突
        next_idx = len(frames_result) + 1
        for sf in screenshot_frames:
            frames_result.append(CarouselFrame(
                frame_index=next_idx,
                image_path=sf["image_path"],
                image_url="",
                page_position="顶部轮播区（截图）",
                link_url="",
            ))
            next_idx += 1

    # 如果仍然没有帧，记录说明
    if not frames_result:
        print(f"    未检测到轮播广告图组件")

    # v10.1: 帧级感知哈希去重 — 同素材变体/多页重复/截图重复帧剔除，
    # 保护 30 帧上限、省 OCR/vision/API 费用
    if len(frames_result) > 1:
        before = len(frames_result)
        dedup_frames = [f for f in frames_result if f.image_path]
        kept = _dedup_frames_by_dhash(
            [{"image_path": f.image_path} for f in dedup_frames], max_distance=4)
        kept_paths = {k["image_path"] for k in kept}
        frames_result = [f for f in frames_result
                         if not f.image_path or f.image_path in kept_paths]
        removed = before - len(frames_result)
        if removed:
            print(f"    v10.1: 帧级内容去重剔除 {removed} 个重复帧（{before}→{len(frames_result)}）")

    return frames_result


if __name__ == "__main__":
    print("carousel_extractor 模块自测")
    print("  此模块需要 Playwright Page 对象，请在 scraper 流程中调用")
