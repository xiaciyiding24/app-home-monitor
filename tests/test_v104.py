# -*- coding: utf-8 -*-
"""
test_v104.py - v10.4 专项回归测试（广告图爬取强化 + 分享能力）

覆盖：
1. _pick_srcset_best：srcset 候选解析（w/x 描述符/data: 过滤/URL 补全）
2. upgrade_image_url：CDN 缩放参数剥离 + 签名 URL 保护
3. _retry_download_frame 高清候选优先（失败回落原始 URL）
4. _convert_webp_to_png：webp 转 PNG（avif 同通道 fail-open）
5. share_exporter：条目归一化 / ZIP 图包 / HTML 画廊 / 分享卡片 / build_share_pack
6. run.py / scheduler 接线：--share 参数签名与透传
"""

import csv
import io
import inspect
import json
import os
import sys
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))


def _make_png(path, size=(320, 150), color=(30, 90, 160)):
    """生成真实 PNG 测试图片"""
    from PIL import Image
    img = Image.new("RGB", size, color)
    img.save(path, "PNG")
    return path


def _make_webp_bytes(size=(64, 64)):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", size, (200, 60, 60)).save(buf, "WEBP")
    return buf.getvalue()


def _fake_frame(tmp, name="frame_1.png", **kw):
    path = _make_png(os.path.join(tmp, name))
    base = dict(frame_index=1, image_path=path,
                image_url="https://cdn.example.com/a/banner.png",
                ocr_text="新户专享 年化3.8%", link_url="https://example.com/act",
                page_position="顶部轮播广告区", page_url="https://example.com/")
    base.update(kw)
    return SimpleNamespace(**base)


def _fake_result(tmp, app_name="测试基金", n_frames=2):
    frames = [_fake_frame(tmp, name=f"frame_{i+1}.png", frame_index=i + 1)
              for i in range(n_frames)]
    return SimpleNamespace(app_name=app_name, app_key="test_fund",
                           timestamp="2026-08-18 09:00:00",
                           carousel_frames=frames, success=True)


# ============================================================
# 1. srcset 高清候选解析
# ============================================================
class TestPickSrcsetBest(unittest.TestCase):
    def test_w_descriptor_picks_largest(self):
        from carousel_extractor import _pick_srcset_best
        srcset = "a_640.jpg 640w, a_1080.jpg 1080w, a_320.jpg 320w"
        self.assertEqual(_pick_srcset_best(srcset), "a_1080.jpg")

    def test_x_descriptor_picks_high_density(self):
        from carousel_extractor import _pick_srcset_best
        srcset = "small.jpg 1x, big.jpg 2x"
        self.assertEqual(_pick_srcset_best(srcset), "big.jpg")

    def test_filters_data_uri(self):
        from carousel_extractor import _pick_srcset_best
        srcset = "data:image/gif;base64,AAA 100w, real.jpg 200w"
        self.assertEqual(_pick_srcset_best(srcset), "real.jpg")

    def test_protocol_relative_completed(self):
        from carousel_extractor import _pick_srcset_best
        url = _pick_srcset_best("//cdn.example.com/b.jpg 800w")
        self.assertEqual(url, "https://cdn.example.com/b.jpg")

    def test_root_relative_completed_by_page_url(self):
        from carousel_extractor import _pick_srcset_best
        url = _pick_srcset_best("/img/c.jpg 500w", "https://bank.com/index.html")
        self.assertEqual(url, "https://bank.com/img/c.jpg")

    def test_relative_joined_by_page_url(self):
        from carousel_extractor import _pick_srcset_best
        url = _pick_srcset_best("banner/d.jpg 500w", "https://bank.com/home/index.html")
        self.assertEqual(url, "https://bank.com/home/banner/d.jpg")

    def test_empty_or_garbage_returns_empty(self):
        from carousel_extractor import _pick_srcset_best
        self.assertEqual(_pick_srcset_best(""), "")
        self.assertEqual(_pick_srcset_best(None), "")
        self.assertEqual(_pick_srcset_best(",,,"), "")
        self.assertEqual(_pick_srcset_best("data:x 1w"), "")


# ============================================================
# 2. CDN 高清原图升级
# ============================================================
class TestUpgradeImageUrl(unittest.TestCase):
    def test_strip_oss_resize(self):
        from carousel_extractor import upgrade_image_url
        url = "https://cdn.example.com/a.jpg?x-oss-process=image/resize,w_640/quality,q_80"
        self.assertEqual(upgrade_image_url(url), "https://cdn.example.com/a.jpg")

    def test_strip_generic_wh_params(self):
        from carousel_extractor import upgrade_image_url
        url = "https://cdn.example.com/b.png?w=300&h=150&from=home"
        out = upgrade_image_url(url)
        self.assertNotIn("w=300", out)
        self.assertNotIn("h=150", out)
        self.assertIn("from=home", out)  # 非缩放参数保留

    def test_strip_qiniu_imagemogr(self):
        from carousel_extractor import upgrade_image_url
        url = "https://cdn.example.com/c.jpg?imageMogr2/thumbnail/300x"
        self.assertEqual(upgrade_image_url(url), "https://cdn.example.com/c.jpg")

    def test_signed_url_untouched(self):
        from carousel_extractor import upgrade_image_url
        url = "https://cdn.example.com/d.jpg?x-oss-process=image/resize,w_640&signature=abc123"
        self.assertEqual(upgrade_image_url(url), url)
        url2 = "https://cdn.example.com/e.jpg?w=300&token=xyz"
        self.assertEqual(upgrade_image_url(url2), url2)

    def test_no_query_unchanged(self):
        from carousel_extractor import upgrade_image_url
        url = "https://cdn.example.com/f.jpg"
        self.assertEqual(upgrade_image_url(url), url)

    def test_non_resize_query_unchanged(self):
        from carousel_extractor import upgrade_image_url
        url = "https://cdn.example.com/g.jpg?v=20260818"
        self.assertEqual(upgrade_image_url(url), url)

    def test_empty_and_non_http(self):
        from carousel_extractor import upgrade_image_url
        self.assertEqual(upgrade_image_url(""), "")
        self.assertEqual(upgrade_image_url(None), "")
        self.assertEqual(upgrade_image_url("/local/a.jpg?w=1"), "/local/a.jpg?w=1")


# ============================================================
# 3. 失败帧重试通道：高清候选优先
# ============================================================
class TestRetryDownloadHighres(unittest.TestCase):
    def test_tries_highres_before_original(self):
        import run
        frame = SimpleNamespace(frame_index=1, image_path="",
                                image_url="https://cdn.example.com/a.jpg?x-oss-process=image/resize,w_640",
                                page_url="https://example.com/")
        tried = []

        def fake_one(f, url, out_dir):
            tried.append(url)
            return len(tried) == 1  # 第一个（高清）就成功

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(run, "_retry_download_one", side_effect=fake_one):
                ok = run._retry_download_frame(frame, td)
        self.assertTrue(ok)
        self.assertEqual(len(tried), 1)
        self.assertNotIn("x-oss-process", tried[0])

    def test_falls_back_to_original_when_highres_fails(self):
        import run
        frame = SimpleNamespace(frame_index=1, image_path="",
                                image_url="https://cdn.example.com/a.jpg?x-oss-process=image/resize,w_640",
                                page_url="")
        tried = []

        def fake_one(f, url, out_dir):
            tried.append(url)
            return len(tried) == 2  # 高清失败，原始成功

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(run, "_retry_download_one", side_effect=fake_one):
                ok = run._retry_download_frame(frame, td)
        self.assertTrue(ok)
        self.assertEqual(len(tried), 2)
        self.assertIn("x-oss-process", tried[1])  # 第二次是原始 URL


# ============================================================
# 4. webp/avif → PNG 转换通道
# ============================================================
class TestImageToPngConversion(unittest.TestCase):
    def test_webp_converts_to_png(self):
        from carousel_extractor import _convert_webp_to_png
        body = _make_webp_bytes()
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "frame_1.webp")
            png = _convert_webp_to_png(body, out)
            self.assertTrue(png.endswith(".png"))
            self.assertTrue(os.path.isfile(png))
            from PIL import Image
            with Image.open(png) as img:
                self.assertEqual(img.format, "PNG")

    def test_invalid_bytes_fail_open(self):
        from carousel_extractor import _convert_webp_to_png
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "frame_1.avif")
            self.assertEqual(_convert_webp_to_png(b"not-an-image", out), "")


# ============================================================
# 5. 分享：条目归一化
# ============================================================
class TestCollectShareItems(unittest.TestCase):
    def test_basic_fields(self):
        from share_exporter import collect_share_items
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td)
            items = collect_share_items([r])
            self.assertEqual(len(items), 2)
            it = items[0]
            self.assertEqual(it["app_name"], "测试基金")
            self.assertEqual(it["ocr_text"], "新户专享 年化3.8%")
            self.assertEqual(it["collected_at"], "2026-08-18 09:00:00")
            self.assertTrue(os.path.isfile(it["image_path"]))

    def test_missing_file_filtered(self):
        from share_exporter import collect_share_items
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td, n_frames=1)
            r.carousel_frames.append(SimpleNamespace(
                frame_index=9, image_path=os.path.join(td, "ghost.png"),
                image_url="", ocr_text="", link_url="",
                page_position="", page_url=""))
            items = collect_share_items([r])
            self.assertEqual(len(items), 1)  # 不存在的图被过滤

    def test_empty_results(self):
        from share_exporter import collect_share_items
        self.assertEqual(collect_share_items([]), [])
        self.assertEqual(collect_share_items(None), [])


# ============================================================
# 6. 分享：ZIP 图包
# ============================================================
class TestExportImageZip(unittest.TestCase):
    def test_zip_structure_and_manifest(self):
        from share_exporter import export_image_zip
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td, app_name="天天基金", n_frames=2)
            out = os.path.join(td, "pack.zip")
            res = export_image_zip([r], out)
            self.assertEqual(res["count"], 2)
            self.assertTrue(os.path.isfile(res["path"]))
            with zipfile.ZipFile(out) as z:
                names = set(z.namelist())
                self.assertIn("manifest.json", names)
                self.assertIn("index.csv", names)
                self.assertIn("README.txt", names)
                self.assertTrue(any(n.startswith("天天基金/frame_") for n in names))
                manifest = json.loads(z.read("manifest.json").decode("utf-8"))
                self.assertEqual(manifest["total_images"], 2)
                self.assertEqual(manifest["apps"]["天天基金"], 2)
                item0 = manifest["items"][0]
                for k in ("app_name", "frame_index", "file", "ocr_text",
                          "image_url", "link_url", "collected_at"):
                    self.assertIn(k, item0)

    def test_csv_readable_and_utf8_sig(self):
        from share_exporter import export_image_zip
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td, app_name="招行", n_frames=1)
            out = os.path.join(td, "p.zip")
            export_image_zip([r], out)
            with zipfile.ZipFile(out) as z:
                raw = z.read("index.csv")
                self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))  # utf-8-sig
                rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
                self.assertEqual(rows[0][0], "APP")
                self.assertEqual(rows[1][0], "招行")

    def test_filename_collision_numbered(self):
        from share_exporter import export_image_zip
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td, app_name="X", n_frames=1)
            # 人为构造同帧号重复（多页采集场景）
            r.carousel_frames.append(_fake_frame(td, name="dup.png", frame_index=1))
            out = os.path.join(td, "p.zip")
            res = export_image_zip([r], out)
            self.assertEqual(res["count"], 2)
            with zipfile.ZipFile(out) as z:
                imgs = [n for n in z.namelist() if n.startswith("X/")]
                self.assertEqual(len(set(imgs)), 2)  # 无覆盖

    def test_empty_results_still_manifest(self):
        from share_exporter import export_image_zip
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "p.zip")
            res = export_image_zip([], out)
            self.assertEqual(res["count"], 0)
            with zipfile.ZipFile(out) as z:
                manifest = json.loads(z.read("manifest.json").decode("utf-8"))
                self.assertEqual(manifest["total_images"], 0)


# ============================================================
# 7. 分享：HTML 画廊
# ============================================================
class TestHtmlGallery(unittest.TestCase):
    def test_embeds_base64_and_metadata(self):
        from share_exporter import generate_html_gallery
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td, app_name="京东金融", n_frames=2)
            out = os.path.join(td, "gallery.html")
            res = generate_html_gallery([r], out)
            self.assertEqual(res["count"], 2)
            content = open(out, encoding="utf-8").read()
            self.assertIn("data:image/jpeg;base64,", content)
            self.assertIn("京东金融", content)
            self.assertIn("新户专享 年化3.8%", content)
            self.assertIn("https://example.com/act", content)  # 跳转链接
            self.assertIn('data-f="京东金融"', content)  # 筛选按钮

    def test_ocr_text_html_escaped(self):
        from share_exporter import generate_html_gallery
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td, n_frames=1)
            r.carousel_frames[0].ocr_text = "<script>alert(1)</script>"
            out = os.path.join(td, "g.html")
            generate_html_gallery([r], out)
            content = open(out, encoding="utf-8").read()
            self.assertNotIn("<script>alert(1)", content)
            self.assertIn("&lt;script&gt;", content)

    def test_max_images_cap(self):
        from share_exporter import generate_html_gallery
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td, n_frames=3)
            out = os.path.join(td, "g.html")
            res = generate_html_gallery([r], out, max_images=1)
            self.assertEqual(res["count"], 1)

    def test_empty_results_no_crash(self):
        from share_exporter import generate_html_gallery
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "g.html")
            res = generate_html_gallery([], out)
            self.assertEqual(res["count"], 0)
            self.assertTrue(os.path.isfile(out))


# ============================================================
# 8. 分享：单图卡片
# ============================================================
class TestShareCard(unittest.TestCase):
    def test_card_generated_with_canvas_size(self):
        from share_exporter import make_share_card, CARD_WIDTH, CARD_INFO_HEIGHT
        with tempfile.TemporaryDirectory() as td:
            item = _fake_frame(td).__dict__
            item["app_name"] = "测试基金"
            item["collected_at"] = "2026-08-18 09:00:00"
            out = os.path.join(td, "card.png")
            path = make_share_card(item, out, fonts_dir=None)  # 字体缺失降级
            self.assertEqual(path, out)
            from PIL import Image
            with Image.open(out) as img:
                self.assertEqual(img.size[0], CARD_WIDTH)
                self.assertEqual(img.size[1], CARD_WIDTH + CARD_INFO_HEIGHT)

    def test_missing_image_returns_empty(self):
        from share_exporter import make_share_card
        with tempfile.TemporaryDirectory() as td:
            item = {"image_path": os.path.join(td, "none.png"), "app_name": "X"}
            self.assertEqual(make_share_card(item, os.path.join(td, "c.png")), "")

    def test_long_ocr_no_crash(self):
        from share_exporter import make_share_card
        with tempfile.TemporaryDirectory() as td:
            item = _fake_frame(td).__dict__
            item["app_name"] = "长文案"
            item["ocr_text"] = "买" * 500
            item["collected_at"] = ""
            out = os.path.join(td, "c.png")
            self.assertEqual(make_share_card(item, out), out)

    def test_fonts_dir_missing_ok(self):
        from share_exporter import _load_cjk_font
        font = _load_cjk_font("/no/such/dir/definitely", 20)
        self.assertIsNotNone(font)


# ============================================================
# 9. 分享：综合入口 build_share_pack
# ============================================================
class TestBuildSharePack(unittest.TestCase):
    def test_parse_formats(self):
        from share_exporter import _parse_formats
        self.assertEqual(_parse_formats("zip"), ["zip"])
        self.assertEqual(_parse_formats("zip,html"), ["zip", "html"])
        self.assertEqual(_parse_formats("all"), ["zip", "html", "card"])
        self.assertEqual(_parse_formats(["HTML", "zip"]), ["html", "zip"])
        self.assertEqual(_parse_formats("garbage"), ["zip", "html"])  # 兜底默认

    def test_zip_only(self):
        from share_exporter import build_share_pack
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td, n_frames=1)
            out = build_share_pack([r], td, formats="zip", base_name="t")
            self.assertIsNotNone(out["zip"])
            self.assertIsNone(out["html"])
            self.assertIsNone(out["cards"])
            self.assertEqual(out["count"], 1)

    def test_all_formats(self):
        from share_exporter import build_share_pack
        with tempfile.TemporaryDirectory() as td:
            r = _fake_result(td, n_frames=2)
            out = build_share_pack([r], td, formats="all", base_name="t")
            self.assertTrue(os.path.isfile(out["zip"]))
            self.assertTrue(os.path.isfile(out["html"]))
            self.assertEqual(len(out["cards"]), 2)
            for p in out["cards"]:
                self.assertTrue(os.path.isfile(p))

    def test_empty_results_no_crash(self):
        from share_exporter import build_share_pack
        with tempfile.TemporaryDirectory() as td:
            out = build_share_pack([], td, formats="all", base_name="empty")
            self.assertEqual(out["count"], 0)
            # 空数据仍产出清单 zip（便于流程一致性），HTML 0 图不崩
            self.assertIsNotNone(out["zip"])

    def test_cards_capped(self):
        from share_exporter import build_share_pack, MAX_CARDS
        with tempfile.TemporaryDirectory() as td:
            # 构造超过上限的帧
            r = _fake_result(td, n_frames=MAX_CARDS + 5)
            out = build_share_pack([r], td, formats="card", base_name="cap")
            self.assertLessEqual(len(out["cards"]), MAX_CARDS)


# ============================================================
# 10. run.py / scheduler 接线
# ============================================================
class TestRunWiring(unittest.TestCase):
    def test_signatures_have_share_params(self):
        import run
        sig1 = inspect.signature(run.run_scrape_and_export)
        self.assertIn("share", sig1.parameters)
        self.assertIn("share_formats", sig1.parameters)
        sig2 = inspect.signature(run.collect_mode)
        self.assertIn("share", sig2.parameters)
        self.assertIn("share_formats", sig2.parameters)

    def test_do_share_export_disabled_returns_empty(self):
        import run
        self.assertEqual(run._do_share_export([], False, "zip,html", None), {})

    def test_do_share_export_enabled_calls_build(self):
        import run
        captured = {}

        def fake_build(results, out_dir, formats="zip,html", fonts_dir=None, base_name=None):
            captured["formats"] = formats
            captured["out_dir"] = out_dir
            return {"zip": None, "html": None, "cards": None, "count": 0}

        with mock.patch.dict(sys.modules):
            import share_exporter
            with mock.patch.object(share_exporter, "build_share_pack", side_effect=fake_build):
                run._do_share_export([], True, "all", "test_report")
        self.assertEqual(captured["formats"], "all")
        self.assertIn("share", captured["out_dir"])

    def test_scheduler_passes_share_options(self):
        from scheduler import Scheduler
        import pathlib
        s = Scheduler("0 9 * * *", "天天基金", headless=True,
                      run_options={"share": True, "share_formats": "zip"})
        captured = {}

        def fake_export(spec, headless=True, output_name=None, **kw):
            captured.update(kw)
            return "x.docx"

        with tempfile.TemporaryDirectory() as td:
            with mock.patch("scheduler.SCHEDULER_LOG_DIR", pathlib.Path(td)), \
                 mock.patch("run.run_scrape_and_export", side_effect=fake_export):
                ok = s._run_once()
        self.assertTrue(ok)
        self.assertTrue(captured.get("share"))
        self.assertEqual(captured.get("share_formats"), "zip")

    def test_cli_defines_share_flags(self):
        """--share / --share-format 参数真实存在于 main() 的 argparse 定义中"""
        import run
        src = inspect.getsource(run.main)
        self.assertIn("--share", src)
        self.assertIn("--share-format", src)
        # schedule 透传含 share
        self.assertIn('"share": args.share', src)


if __name__ == "__main__":
    unittest.main()
