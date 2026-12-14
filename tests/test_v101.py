# -*- coding: utf-8 -*-
"""v10.1 模块测试：banner 轮播抓取与分析强化。

覆盖：bg 扫描 JS 常量 / 多 url 拆分 / dHash 帧去重 / iframe·shadow 扫描 /
swiper 稳定等待 / canvas 连拍 / 箭头指示器 / 配置精配覆盖 / 失败帧重试 / vision 页面截图模式。

全部离线 mock，无网络请求。
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.dont_write_bytecode = True

import pytest

SKILL_DIR = Path(__file__).resolve().parent.parent


# ============================================================
# 1. 纯函数：多 url() 拆分
# ============================================================

class TestSplitBgUrls:
    def test_multiple_urls(self):
        from carousel_extractor import _split_bg_urls
        urls = _split_bg_urls("url(a.jpg), url(b.jpg) linear-gradient(red, blue)")
        assert urls == ["a.jpg", "b.jpg"]

    def test_quoted_and_unquoted(self):
        from carousel_extractor import _split_bg_urls
        urls = _split_bg_urls("url(\"c d.jpg\"), url('e.png'), url(f.webp)")
        assert "c d.jpg" in urls and "e.png" in urls and "f.webp" in urls

    def test_data_uri_filtered(self):
        from carousel_extractor import _split_bg_urls
        urls = _split_bg_urls("url(data:image/png;base64,AAAA), url(real.jpg)")
        assert urls == ["real.jpg"]

    def test_empty_and_none(self):
        from carousel_extractor import _split_bg_urls
        assert _split_bg_urls("") == []
        assert _split_bg_urls("none") == []
        assert _split_bg_urls(None) == []


# ============================================================
# 2. dHash 帧级去重
# ============================================================

class TestDhash:
    def _make_gradient(self, path, start_color, end_color):
        """生成水平渐变图（纯色图无梯度，dHash 全 0 无区分度）。"""
        try:
            from PIL import Image
        except ImportError:
            pytest.skip("Pillow 未安装")
        w, h = 60, 40
        img = Image.new("RGB", (w, h))
        for x in range(w):
            t = x / (w - 1)
            color = tuple(int(start_color[i] + (end_color[i] - start_color[i]) * t)
                          for i in range(3))
            for y in range(h):
                img.putpixel((x, y), color)
        img.save(path)

    def test_dhash_same_image_same_hash(self):
        from carousel_extractor import _dhash_image, _hamming_distance
        tmp = tempfile.mkdtemp()
        try:
            p1 = os.path.join(tmp, "a.png")
            p2 = os.path.join(tmp, "b.png")
            self._make_gradient(p1, (200, 30, 30), (30, 200, 30))
            self._make_gradient(p2, (200, 30, 30), (30, 200, 30))
            h1, h2 = _dhash_image(p1), _dhash_image(p2)
            assert h1 and h1 == h2
            assert _hamming_distance(h1, h2) == 0
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_dhash_different_image_far(self):
        from carousel_extractor import _dhash_image, _hamming_distance
        tmp = tempfile.mkdtemp()
        try:
            p1 = os.path.join(tmp, "a.png")
            p2 = os.path.join(tmp, "b.png")
            # 红→绿（灰度递增）vs 黄→蓝（灰度递减）：dHash 方向相反
            self._make_gradient(p1, (200, 30, 30), (30, 200, 30))
            self._make_gradient(p2, (220, 220, 30), (30, 30, 200))
            h1, h2 = _dhash_image(p1), _dhash_image(p2)
            assert _hamming_distance(h1, h2) > 4
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_dhash_missing_file_fail_open(self):
        from carousel_extractor import _dhash_image
        assert _dhash_image("/nonexistent/x.png") == ""

    def test_dedup_frames_by_dhash(self):
        from carousel_extractor import _dedup_frames_by_dhash
        tmp = tempfile.mkdtemp()
        try:
            p1 = os.path.join(tmp, "a.png")
            p2 = os.path.join(tmp, "b.png")
            p3 = os.path.join(tmp, "c.png")
            self._make_gradient(p1, (200, 30, 30), (30, 200, 30))
            self._make_gradient(p2, (200, 30, 30), (30, 200, 30))  # 与 p1 同内容
            self._make_gradient(p3, (220, 220, 30), (30, 30, 200))  # 反向渐变 = 不同内容
            frames = [{"image_path": p1}, {"image_path": p2}, {"image_path": p3},
                      {"image_path": ""}]  # 无图帧保留
            kept = _dedup_frames_by_dhash(frames, max_distance=4)
            assert len(kept) == 3  # p1/p2 去重留 1，p3 保留，无图帧保留
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ============================================================
# 3. 扫描/定位 JS 常量
# ============================================================

class TestScanJsConstants:
    def test_scan_js_covers_pseudo_elements(self):
        from carousel_extractor import _CAROUSEL_SCAN_JS
        assert "::before" in _CAROUSEL_SCAN_JS
        assert "::after" in _CAROUSEL_SCAN_JS

    def test_scan_js_covers_multi_url_and_data_bg(self):
        from carousel_extractor import _CAROUSEL_SCAN_JS
        assert "splitBgUrls" in _CAROUSEL_SCAN_JS
        assert "data-bg" in _CAROUSEL_SCAN_JS
        assert "data-background" in _CAROUSEL_SCAN_JS

    def test_scan_js_covers_shadow_dom(self):
        from carousel_extractor import _CAROUSEL_SCAN_JS
        assert "shadowRoot" in _CAROUSEL_SCAN_JS
        assert "walkShadow" in _CAROUSEL_SCAN_JS

    def test_scan_js_has_perf_limit(self):
        from carousel_extractor import _CAROUSEL_SCAN_JS
        assert "2000" in _CAROUSEL_SCAN_JS  # 节点数性能上限

    def test_box_js_locates_container(self):
        from carousel_extractor import _CAROUSEL_BOX_JS
        for sel in [".swiper", ".banner", ".carousel", ".focus", ".hero"]:
            assert sel in _CAROUSEL_BOX_JS

    def test_swiper_next_js(self):
        from carousel_extractor import _SWIPER_NEXT_JS
        assert "slideNext" in _SWIPER_NEXT_JS
        assert "mySwiper" in _SWIPER_NEXT_JS


# ============================================================
# 4. 指示器扩展（箭头）
# ============================================================

class TestIndicatorExpansion:
    def test_arrow_selectors_added(self):
        from carousel_extractor import INDICATOR_SELECTORS
        joined = "|".join(INDICATOR_SELECTORS)
        assert "swiper-button-next" in joined
        assert "swiper-button-prev" in joined
        assert "arrow" in joined

    def test_autoplay_burst_exists(self):
        import inspect
        from carousel_extractor import _autoplay_burst_shots
        sig = inspect.signature(_autoplay_burst_shots)
        assert sig.parameters["max_shots"].default == 8
        assert sig.parameters["interval"].default == 2.0

    def test_wait_swiper_stable_exists(self):
        import inspect
        from carousel_extractor import _wait_swiper_stable
        sig = inspect.signature(_wait_swiper_stable)
        assert sig.parameters["samples"].default == 3


# ============================================================
# 5. app_registry 精配覆盖
# ============================================================

class TestCarouselOverrides:
    def test_override_keys_exist_in_apps(self):
        """_CAROUSEL_OVERRIDES 每个 key 必须存在于 APPS（防拼错）。"""
        from app_registry import APPS, _CAROUSEL_OVERRIDES
        for key in _CAROUSEL_OVERRIDES:
            assert key in APPS, f"精配 key {key} 不在 APPS 中"

    def test_tiantian_fund_has_special_selector(self):
        """天天基金应有文档精配的 .banner_box / #top_banner 选择器。"""
        from app_registry import APPS
        sel = APPS["tiantian_fund"].carousel_selector
        assert ".banner_box img" in sel
        assert "#top_banner img" in sel

    def test_override_applied_over_template(self):
        """精配 APP 的选择器应不同于类别模板（至少包含模板外的选择器）。"""
        from app_registry import APPS, _CATEGORY_SELECTORS, _CAROUSEL_OVERRIDES
        for key, override in _CAROUSEL_OVERRIDES.items():
            cfg = APPS[key]
            # 覆盖后的选择器应等于精配值
            assert cfg.carousel_selector == override, f"{key} 选择器未生效"
        # 未精配的 APP 仍用模板
        non_override = next(k for k in APPS if k not in _CAROUSEL_OVERRIDES)
        template_sel = _CATEGORY_SELECTORS[APPS[non_override].category][1]
        assert APPS[non_override].carousel_selector == template_sel


# ============================================================
# 6. 失败帧重试通道
# ============================================================

class TestRetryDownload:
    def test_invalid_url_returns_false(self):
        from run import _retry_download_frame
        from types import SimpleNamespace
        frame = SimpleNamespace(image_url="", image_path="", frame_index=1, page_url="")
        assert _retry_download_frame(frame, "/tmp/x") is False

    def test_non_http_url_returns_false(self):
        from run import _retry_download_frame
        from types import SimpleNamespace
        frame = SimpleNamespace(image_url="ftp://x/y.png", image_path="",
                                frame_index=1, page_url="")
        assert _retry_download_frame(frame, "/tmp/x") is False


# ============================================================
# 7. vision 页面截图模式
# ============================================================

class TestVisionPageShot:
    def test_page_shot_prompt_exists(self):
        from vision_verify import PAGE_SHOT_PROMPT
        assert "页面截图" in PAGE_SHOT_PROMPT
        assert "ad_slogan" in PAGE_SHOT_PROMPT
        assert "轮播" in PAGE_SHOT_PROMPT

    def test_verify_image_has_is_page_shot_param(self):
        import inspect
        from vision_verify import verify_image
        sig = inspect.signature(verify_image)
        assert "is_page_shot" in sig.parameters
        assert sig.parameters["is_page_shot"].default is False


# ============================================================
# 8. extract_carousel_frames 30 帧上限与去重链路（结构断言）
# ============================================================

class TestExtractFramesStructure:
    def test_max_frames_cap_constant(self):
        """30 帧软上限常量存在。"""
        from carousel_extractor import extract_carousel_frames
        import inspect
        src = inspect.getsource(extract_carousel_frames)
        assert "30" in src  # 截断逻辑保留

    def test_dedup_wired_into_extract(self):
        """extract_carousel_frames 应调用 dHash 去重。"""
        from carousel_extractor import extract_carousel_frames
        import inspect
        src = inspect.getsource(extract_carousel_frames)
        assert "_dedup_frames_by_dhash" in src

    def test_iframe_scan_wired(self):
        """_find_carousel_images_robust 应遍历 page.frames。"""
        from carousel_extractor import _find_carousel_images_robust
        import inspect
        src = inspect.getsource(_find_carousel_images_robust)
        assert "page.frames" in src
        assert "_CAROUSEL_SCAN_JS" in src
        assert "_wait_swiper_stable" in src
