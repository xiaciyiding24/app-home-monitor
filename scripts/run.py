# -*- coding: utf-8 -*-
"""
run.py - 主入口（小白友好·一键上手）

调用顺序：
1. auto_install() —— 首次运行自动装齐所有依赖
2. argparse 解析用户参数
3. 根据子命令分派：
   - 默认 / --apps / --preset : 一次性爬取
   - --collect                : 增量爬取（入库 sqlite）
   - --schedule               : 周期爬取（真 cron）
   - --check-env              : 环境检测
   - --guide                  : 5 分钟上手向导
   - --list-apps              : 列出全部 APP
   - --setup                  : 显式环境准备

小白友好特性：
- 默认参数：headless=True / embed_fonts=True / with_trend=True
- 错误：FriendlyError（人话 + 指引）
- 进度：rich 进度条
- 预设：--preset beginner 自动展开 8 家
- 向导：--guide 5 步图文
"""

from __future__ import annotations
import os
import sys
import argparse
import time
from datetime import datetime
from pathlib import Path

# v7.4 防御性补丁：禁用 .pyc 生成（避免某些上传工具把 __pycache__/*.pyc 拒收）
# 等价于 `python -B`，但确保即使不带 -B 参数也不生成 .pyc
sys.dont_write_bytecode = True

SCRIPTS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS_DIR))
BASE_DIR = SCRIPTS_DIR.parent
DATA_DIR = BASE_DIR / "data"
FONTS_DIR = BASE_DIR / "assets" / "fonts"
OUTPUT_DIR = DATA_DIR / "output"


# ============================================================
# CLI 主入口
# ============================================================
def main():
    parser = argparse.ArgumentParser(
        description="app-home-monitor - 金融 APP 首页 banner + 展示信息抓取 → Word 报告",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例：
  python run.py --preset beginner                  小白套餐（8 家基金销售 APP）
  python run.py --apps "天天基金,京东金融,和讯"     指定 APP
  python run.py --apps "基金销售"                   按类别
  python run.py --collect --apps all               增量采集（写 sqlite）
  python run.py --schedule "0 9 * * *" --apps all  每天 9 点定时
  python run.py --guide                            5 分钟上手
  python run.py --check-env                        环境检测
  python run.py --list-apps                        列出全部 APP
  python run.py --setup                            一键装环境
        """,
    )
    parser.add_argument("--apps", type=str, default=None,
                        help='要爬取的数据源: "all" / "第三方销售,券商,银行" / "招行" / "full_market"')
    parser.add_argument("--preset", type=str, default=None,
                        choices=["beginner", "fund_sales", "third_party", "internet_finance", "full_market"],
                        help="预设套餐（full_market=全量机构：第三方销售+券商+银行）")
    parser.add_argument("--no-headless", action="store_true",
                        help="有头模式（显示浏览器窗口）")
    parser.add_argument("--interactive", action="store_true",
                        help="交互模式")
    parser.add_argument("--collect", action="store_true",
                        help="增量模式（写 sqlite + 出 Word + 可后续 diff）")
    parser.add_argument("--schedule", type=str, default=None,
                        help='定时 cron 表达式，如 "0 9 * * 1"')
    parser.add_argument("--output", type=str, default=None,
                        help="输出文件名（不含扩展名）")
    parser.add_argument("--db", type=str, default="data/monitor.db",
                        help="sqlite 数据库路径（--collect 模式）")
    parser.add_argument("--check-env", action="store_true",
                        help="检查环境依赖")
    parser.add_argument("--guide", action="store_true",
                        help="5 分钟上手向导")
    parser.add_argument("--list-apps", action="store_true",
                        help="列出全部 APP")
    parser.add_argument("--setup", action="store_true",
                        help="显式环境准备（setup.py 等价入口）")
    parser.add_argument("--skip-auto-install", action="store_true",
                        help="跳过自动安装")
    parser.add_argument("--with-vision", action="store_true",
                        help="低置信度帧自动调视觉模型")
    parser.add_argument("--with-llm-comment", action="store_true",
                        help="自动点评启用 LLM 整页点评（需 VISION_API_KEY）")
    parser.add_argument("--strict", action="store_true",
                        help="严格模式：任何环境缺失都 raise（CI 用）")
    # ===== v8 多数据源与时间范围 =====
    parser.add_argument("--source-type", type=str, default=None,
                        choices=["app", "website", "media", "forum", "social"],
                        help="数据源类型过滤（app/website/media/forum/social）")
    parser.add_argument("--since", type=str, default=None,
                        help='时间范围起点 "YYYY-MM-DD" 或 "YYYY-MM-DD HH:MM"')
    parser.add_argument("--until", type=str, default=None,
                        help='时间范围终点 "YYYY-MM-DD" 或 "YYYY-MM-DD HH:MM"')
    parser.add_argument("--query", action="store_true",
                        help="时间范围查询模式：从数据库读窗口数据出对比报告（配合 --since/--until）")
    parser.add_argument("--with-video", action="store_true",
                        help="视频广告增强：视频海报帧 OCR 提取广告语（v10.3 实装；"
                             "完整下载→抽帧→ASR 仍规划中）")
    parser.add_argument("--with-llm-analysis", action="store_true",
                        help="文本/情感分析启用模型级（复用 VISION_API_KEY；无 key 自动降级词典）")
    parser.add_argument("--proxy", type=str,
                        default=os.environ.get("MONITOR_PROXY"),
                        help="v10.2 爬取强化：代理地址（http://host:port 或 socks5://host:port；"
                             "缺省读环境变量 MONITOR_PROXY）")
    # ===== v10.4 广告图分享 =====
    parser.add_argument("--share", action="store_true",
                        help="v10.4：跑完后生成广告图分享包（ZIP 图包/HTML 画廊/单图卡片）")
    parser.add_argument("--share-format", type=str, default="zip,html",
                        help="v10.4：分享格式，zip/html/card 逗号组合或 all（默认 zip,html）")
    # ===== v10.5 定向搜索与深度分析 =====
    parser.add_argument("--search", type=str, default=None,
                        help='v10.5：定向搜索模式——按关键词在媒体/论坛/自媒体站内检索并入库，'
                             '如 --search 招商银行')
    parser.add_argument("--keyword", type=str, default=None,
                        help="v10.5：--query 模式关键词过滤（标题/正文命中才计入分析）")
    args = parser.parse_args()

    # 1. 纯信息 / 纯读库命令：必须在 auto_install 之前分派
    # BUG FIX(v7.5-4): 之前 auto_install 排在最前，导致 --list-apps / --guide / --check-env
    # 也要先下载 150MB Chromium + Tesseract + 字体，实测 3 分钟零输出。
    # 这些命令不碰浏览器/OCR，且 --check-env 的语义本就是"检测"而非"安装"。
    if args.guide:
        show_guide()
        return

    if args.check_env:
        check_environment()
        return

    if args.list_apps:
        list_apps()
        return

    # v8：时间范围查询模式（读数据库，不爬取）
    if args.query:
        from query_engine import query_range, render_range_report
        from storage import RunStorage
        # v10.3: 窗口缺失时给出明确提示（此前静默返回全量数据，易误读为窗口结果）
        if not args.since and not args.until:
            print("⚠️ 未指定 --since/--until，将返回数据库全部历史数据。")
            print("   示例: --query --since 2026-08-01 --until 2026-08-31")
            print()
        storage = RunStorage(args.db)
        report = query_range(storage, since=args.since, until=args.until,
                             source_type=args.source_type,
                             keyword=args.keyword)  # v10.5: 关键词过滤+深度分析
        print(render_range_report(report))
        return

    # 2. 自动安装（除非显式跳过）
    if not args.skip_auto_install:
        try:
            import _auto_install
            # BUG FIX: --strict 标志之前是死参数（定义未使用），现传给 auto_install
            # 用于 CI 环境：任何环境缺失都 raise
            if args.strict:
                os.environ["APP_HOME_MONITOR_AUTOINSTALL_STRICT"] = "1"
            _auto_install.auto_install(quiet=False)
        except Exception as e:
            # BUG FIX(v7.5-8): --strict 承诺"任何环境缺失都 raise"，但外层 except
            # 把 auto_install 抛的 RuntimeError 一起吞了，等于把该标志废掉。
            if args.strict:
                raise
            print(f"⚠️ 自动安装异常（继续运行）: {e}")

    # 3. 显式 setup
    if args.setup:
        import setup
        setup.main()
        return

    # v10.5: 定向搜索模式（站内搜索关键词 → 入库，需浏览器，排在 auto_install 之后）
    if args.search:
        search_mode(args.search, headless=not args.no_headless,
                    db_path=args.db, proxy=args.proxy)
        return

    # 4. 子命令分派
    if args.schedule:
        from scheduler import run_scheduled
        apps_spec = _resolve_apps_spec(args)
        # v10.3 修复: --schedule 路径此前只透传 3 个参数，
        # --proxy / --with-vision / --with-llm-* / --with-video 全部被静默丢弃
        run_scheduled(args.schedule, apps_spec, not args.no_headless,
                      run_options={
                          "proxy": args.proxy,
                          "with_vision": args.with_vision,
                          "with_llm_comment": args.with_llm_comment,
                          "with_llm_analysis": args.with_llm_analysis,
                          "with_video": args.with_video,
                          # v10.4: 分享参数同样透传（此前类参数均在丢弃之列）
                          "share": args.share,
                          "share_formats": args.share_format,
                      })
        return

    if args.interactive:
        interactive_mode()
        return

    # 默认 / --apps / --preset / --collect
    apps_spec = _resolve_apps_spec(args)
    if not apps_spec:
        # 没有任何输入：显示快速开始
        print()
        print("💡 提示：你没有指定要爬取的 APP。试试以下之一：")
        print()
        print("   python scripts/run.py --preset beginner   （小白套餐，8 家）")
        print("   python scripts/run.py --apps 天天基金      （单家）")
        print("   python scripts/run.py --apps 基金销售      （按类别，9+ 家）")
        print("   python scripts/run.py --guide              （5 分钟上手）")
        print()
        return

    if args.collect:
        collect_mode(apps_spec, headless=not args.no_headless,
                     db_path=args.db, output_name=args.output,
                     with_vision=args.with_vision,
                     with_llm_comment=args.with_llm_comment,
                     with_llm_analysis=args.with_llm_analysis,
                     with_video=args.with_video,      # v10.3: 接线（此前死参数）
                     proxy=args.proxy,
                     share=args.share, share_formats=args.share_format)  # v10.4
    else:
        run_scrape_and_export(apps_spec, headless=not args.no_headless,
                              output_name=args.output,
                              with_vision=args.with_vision,
                              with_llm_comment=args.with_llm_comment,
                              with_llm_analysis=args.with_llm_analysis,
                              with_video=args.with_video,   # v10.3: 接线（此前死参数）
                              proxy=args.proxy,
                              share=args.share, share_formats=args.share_format)  # v10.4


# ============================================================
# 参数解析
# ============================================================
def _retry_download_frame(frame, output_dir: str) -> bool:
    """v10.1: 下载失败帧重试通道（urllib 直连，带 UA/Referer）。

    采集阶段 _download_image 失败的帧 image_path 为空但 image_url 保留，
    此处按 URL 重试下载，成功则回填 frame.image_path 供 OCR 使用。

    v10.3 修复: 此前魔数校验用 8 字节切片对比 4 字节 JPEG/6 字节 GIF 常量，
    永远不相等——JPEG 轮播图（最常见格式）全部被拒收。改用
    scraper.sniff_image_format 统一嗅检。
    """
    url = getattr(frame, "image_url", "") or ""
    if not url or not url.startswith(("http://", "https://")):
        return False
    # v10.4: 先试高清升级版（剥离 CDN 缩放参数），失败回落原始 URL
    from carousel_extractor import upgrade_image_url
    candidates = []
    highres = upgrade_image_url(url)
    if highres and highres != url:
        candidates.append(highres)
    candidates.append(url)
    for cand in candidates:
        if _retry_download_one(frame, cand, output_dir):
            return True
    return False


def _retry_download_one(frame, url: str, output_dir: str) -> bool:
    """按指定 URL 重试下载单帧（v10.4 从 _retry_download_frame 拆出）。"""
    try:
        import urllib.request
        from scraper import sniff_image_format
        req = urllib.request.Request(url, headers={
            "User-Agent": ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) "
                           "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.2 "
                           "Mobile/15E148 Safari/604.1"),
            "Referer": getattr(frame, "page_url", "") or "",
            "Accept": "image/avif,image/webp,image/*,*/*;q=0.8",
        })
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read()
        if len(body) < 100:
            return False
        # 魔数校验（非图片内容不落盘）—— v10.3 统一嗅检
        fmt = sniff_image_format(body)
        if not fmt:
            return False
        os.makedirs(output_dir, exist_ok=True)
        ext = {"png": ".png", "jpg": ".jpg", "gif": ".gif",
               "webp": ".webp", "bmp": ".bmp", "avif": ".avif"}[fmt]
        path = os.path.join(output_dir, f"frame_{frame.frame_index}_retry{ext}")
        with open(path, "wb") as f:
            f.write(body)
        frame.image_path = path
        print(f"    ✅ 失败帧重试下载成功: {frame.frame_index} → {os.path.basename(path)}")
        return True
    except Exception as e:
        print(f"    ⚠️ 失败帧重试下载失败: {e}")
        return False


def _ocr_video_posters(results, with_video: bool):
    """v10.3 实装: --with-video 视频广告深度采集（轻量闭环）。

    自 v8 起 --with-video 一直是死参数（CLI 定义了但从未接线）。
    v10.3 最小实装：对采集阶段已拿到的视频海报帧逐条 OCR，填充
    VideoItem.ocr_combined（Word 板块 9 的"字幕/OCR摘要"列自此有内容）。
    完整链路（下载视频→ffmpeg 抽帧→ASR）仍按 v8 规划留待后续版本。
    """
    if not with_video:
        return
    from ocr_extractor import extract_text_from_image
    total = 0
    for r in results:
        for v in getattr(r, "videos", []) or []:
            poster = getattr(v, "poster_path", "") or ""
            if not poster or not os.path.exists(poster):
                continue
            if getattr(v, "ocr_combined", ""):
                continue  # 已有内容（未来 ASR 链路填充）不覆盖
            try:
                ocr = extract_text_from_image(poster)
            except Exception:
                continue
            text = (ocr.get("text") or "").strip()
            if text:
                v.ocr_combined = text[:500]
                total += 1
    if total:
        print(f"  🎬 视频海报 OCR: {total} 条（填充字幕/OCR摘要列）")


def _prepare_ad_slots(results):
    """v11: 采集/视频OCR完成后统一归一化广告位（不阻断主流程）。

    返回 (ad_slot_report, slot_count)。报告供 Word 板块 14 使用；
    ScrapeResult.slots 同步供 storage 入库，保证采集与分析同一份数据。
    """
    try:
        from ad_slot_extractor import enrich_results, completeness_summary
        from ad_slot_comparator import full_ad_slot_report
        n_slots = enrich_results(results)
        report = full_ad_slot_report(results)
        report["completeness"] = completeness_summary(results)
        print(f"  🅰️ 广告位归一化: {n_slots} 位（{len(results)} 源）")
        return report, n_slots
    except Exception as e:
        print(f"  ⚠️ 广告位归一化失败（不影响主流程）: {e}")
        return None, 0


def _resolve_apps_spec(args) -> str:
    """根据 --preset / --apps / 推荐 等解析出最终 spec"""
    from app_registry import PRESET_ALIASES, get_preset_apps, BEGINNER_PRESET

    if args.preset:
        apps_keys = get_preset_apps(args.preset)
        return ",".join(apps_keys)

    if args.apps:
        spec = args.apps.strip()
        # 预设别名（如"推荐" → beginner）
        if spec in PRESET_ALIASES:
            target = PRESET_ALIASES[spec]
            if target == "beginner":
                return ",".join(BEGINNER_PRESET)
            return spec
        return spec

    return ""


# ============================================================
# 上手向导
# ============================================================
def show_guide():
    print()
    print("=" * 60)
    print("  📖 app-home-monitor 5 分钟上手向导")
    print("=" * 60)
    print()
    print("Step 1/5 ✅ 检查环境（首次运行会自动装）")
    print("   > python scripts/run.py --check-env")
    print()
    print("Step 2/5 🚀 小白套餐：直接跑 8 家基金销售 APP")
    print("   > python scripts/run.py --preset beginner")
    print("   - 约 3-8 分钟完成")
    print("   - 输出：data/output/APP首页监控报告_*.docx")
    print()
    print("Step 3/5 🔍 想换 APP？")
    print("   > python scripts/run.py --apps 天天基金           # 单家")
    print("   > python scripts/run.py --apps \"天天基金,京东金融\" # 多家")
    print("   > python scripts/run.py --apps 基金销售            # 按类别")
    print("   > python scripts/run.py --list-apps                # 全部")
    print()
    print("Step 4/5 📈 跑第 2 次看 diff（增量对比）")
    print("   > python scripts/run.py --collect --apps 天天基金")
    print("   > python scripts/run.py --collect --apps 天天基金  # 1 小时后再跑")
    print("   - Word 第 4 板块会显示广告语变化、新增/消失的帧与产品")
    print()
    print("Step 5/5 ⏰ 想每天自动跑？")
    print("   > python scripts/run.py --schedule \"0 9 * * *\" --apps all")
    print("   - 每天 9:00 自动跑")
    print("   - Ctrl+C 停止")
    print()
    print("=" * 60)
    print("  💡 关键路径")
    print("     Word 报告  : data/output/*.docx")
    print("     数据库    : data/monitor.db")
    print("     截图      : data/screenshots/")
    print("     轮播图    : data/carousel_images/")
    print("     日志      : data/scheduler_logs/")
    print("=" * 60)
    print()


# ============================================================
# 环境检测
# ============================================================
def check_environment():
    """环境检测（友好版）"""
    print("=" * 60)
    print("  app-home-monitor 环境检测")
    print("=" * 60)
    print()

    # Python
    from errors import check_python
    py_ver = check_python()
    print(f"  ✅ Python {py_ver}")

    # pip 依赖
    try:
        from errors import check_pip_deps
        status = check_pip_deps()
        print(f"  ✅ pip 依赖 {len(status)} 项全部就位")
    except Exception as e:
        print(f"  ❌ pip 依赖: {e}")
        return 1

    # Chromium
    try:
        from errors import check_chromium
        if check_chromium():
            print("  ✅ Playwright Chromium 已就位")
    except Exception as e:
        print(f"  ❌ Chromium: {e}")
        return 1

    # Tesseract
    try:
        from errors import check_tesseract
        ver = check_tesseract()
        print(f"  ✅ Tesseract OCR ({ver})")
    except Exception as e:
        print(f"  ⚠️ Tesseract: {e}")
        print("     跑 `python scripts/setup.py --with-tesseract` 装")

    # 字体
    try:
        from errors import check_fonts
        check_fonts(str(FONTS_DIR))
        print(f"  ✅ 思源字体 4 个")
    except Exception as e:
        print(f"  ⚠️ 字体: {e}")
        print("     跑 `python scripts/setup.py` 自动下载")

    # tessdata
    try:
        from errors import check_tessdata
        check_tessdata(str(BASE_DIR / "assets" / "tessdata"))
        print(f"  ✅ OCR 语言包")
    except Exception as e:
        print(f"  ⚠️ OCR 语言包: {e}")

    # 视觉模型
    print()
    print("视觉模型（可选）：")
    if os.environ.get("VISION_API_KEY"):
        print("  ✅ VISION_API_KEY 已配置")
    else:
        print("  ⚠️ 未配置 VISION_API_KEY（低置信度 OCR 帧不调视觉模型）")

    # 注册表
    print()
    try:
        from app_registry import get_all_apps, BEGINNER_PRESET
        apps = get_all_apps()
        print(f"  ✅ APP 注册表：{len(apps)} 家（含 BEGINNER_PRESET {len(BEGINNER_PRESET)} 家）")
    except Exception as e:
        print(f"  ❌ 注册表: {e}")

    print()
    print("=" * 60)
    print("  🎉 环境就绪！可以开始使用：")
    print("     python scripts/run.py --preset beginner")
    print("=" * 60)
    return 0


# ============================================================
# 列出 APP
# ============================================================
def list_apps():
    from app_registry import get_apps_by_category, CATEGORY_ORDER, BEGINNER_PRESET, all_configs
    all_sources = all_configs()
    print()
    print("=" * 60)
    print(f"  app-home-monitor 已支持 {len(all_sources)} 个数据源"
          f"（APP {len(get_apps_by_category(c) for c in CATEGORY_ORDER) if False else sum(len(get_apps_by_category(c)) for c in CATEGORY_ORDER)} 家 + 官网/媒体/论坛/自媒体）")
    print(f"  BEGINNER_PRESET（小白套餐）共 {len(BEGINNER_PRESET)} 家：")
    print("  " + ", ".join(BEGINNER_PRESET))
    print("=" * 60)
    for cat in CATEGORY_ORDER:
        apps = {k: v for k, v in all_sources.items() if v.category == cat}
        if not apps:
            continue
        full = sum(1 for a in apps.values() if a.scrapable == "full")
        partial = sum(1 for a in apps.values() if a.scrapable == "partial")
        none = sum(1 for a in apps.values() if a.scrapable == "none")
        print()
        print(f"【{cat}】({len(apps)}个) ✅{full} 🟡{partial} ❌{none}")
        for app in apps.values():
            emoji = {"full": "✅", "partial": "🟡", "none": "❌"}[app.scrapable]
            url = app.url or f"(复用 {app.website_of})"
            print(f"  {emoji} {app.name:<16}  {app.key:<20}  {url}")


# ============================================================
# 一次性爬取
# ============================================================
def _do_share_export(results, share: bool, share_formats: str, output_name) -> Dict:
    """v10.4: 广告图分享包导出（--share 接线入口）。

    异常全部 fail-open（分享失败不应让已完成的爬取+Word 报废）。
    未开启时返回空 dict。
    """
    if not share:
        return {}
    try:
        from share_exporter import build_share_pack
        print(f"\n--- 第5步：生成广告图分享包（{share_formats}）---")
        base = output_name or f"广告图分享包_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        packs = build_share_pack(results, str(DATA_DIR / "share"),
                                 formats=share_formats, fonts_dir=str(FONTS_DIR),
                                 base_name=base)
        print(f"  分享图片：{packs.get('count', 0)} 张")
        return packs
    except Exception as e:
        print(f"  ⚠️ 分享包生成失败（不影响主流程）: {e}")
        return {}


def run_scrape_and_export(apps_spec: str, headless: bool = True,
                          output_name: str = None,
                          with_vision: bool = False,
                          with_llm_comment: bool = False,
                          with_llm_analysis: bool = False,
                          with_video: bool = False,
                          proxy: str = None,
                          share: bool = False,
                          share_formats: str = "zip,html") -> str:
    """执行爬取+OCR+视觉校验+Word导出全流程

    Args:
        apps_spec: APP规格
        headless: 是否无头
        output_name: 输出文件名（不含 .docx）
        with_vision: 低置信度帧调视觉模型
        with_llm_comment: 自动点评启用 LLM 整页点评（v7.4 新增）
        with_llm_analysis: 文本/情感分析启用模型级（v8 阶段2）
        with_video: 视频广告深度采集（v8 阶段2）
        proxy: v10.2 爬取强化 B：代理地址（None 不启用）
        share: v10.4：跑完后生成广告图分享包
        share_formats: v10.4：分享格式（zip/html/card 逗号组合或 all）

    Returns:
        生成的Word路径
    """
    from app_registry import resolve_sources
    from collector import collect_sources
    from ocr_extractor import extract_text_from_image
    from vision_verify import is_vision_available, verify_image
    from word_exporter import create_word_report
    from page_module_extractor import extract_modules_safe

    print()
    print("=" * 60)
    print("  app-home-monitor 金融机构公告广告监控")
    print("=" * 60)

    # 1. 解析数据源（v8 多数据源）
    app_configs = resolve_sources(apps_spec)
    if not app_configs:
        from errors import raise_friendly, ErrorCode
        raise_friendly(ErrorCode.APP_NOT_FOUND, detail=f"输入: {apps_spec}")
    print(f"\n将监控 {len(app_configs)} 个数据源：{', '.join(a.name for a in app_configs.values())}")

    # 2. 采集（按 source_type 分派；v10.2 代理透传）
    print(f"\n--- 第1步：采集（Playwright）---")
    if proxy:
        print(f"  🌐 代理: {proxy}")
    t0 = time.time()
    results = collect_sources(app_configs, str(DATA_DIR), headless=headless, proxy=proxy)
    print(f"  耗时: {time.time() - t0:.1f}s")

    # 3. 页面模块已在 scraper 内部提取（v7.4 修复）
    print(f"\n--- 第2步：页面模块已在爬取时提取 ---")
    total_modules = sum(len(getattr(r, "page_modules", []) or []) for r in results)
    print(f"  共提取 {total_modules} 个页面模块")

    # 4. OCR + 视觉校验
    print(f"\n--- 第3步：OCR 提取广告语（v10.1 并发）---")
    vision_available = is_vision_available()
    if with_vision and not vision_available:
        print("  ⚠️ VISION_API_KEY 未配置，自动跳过视觉校验")
    # v10.1: OCR 并发批处理（ThreadPoolExecutor）+ 失败帧下载重试
    from concurrent.futures import ThreadPoolExecutor, as_completed
    ocr_tasks: List[tuple] = []  # (result, frame)
    for result in results:
        if not result.carousel_frames:
            continue
        for frame in result.carousel_frames:
            if not frame.image_path or not os.path.exists(frame.image_path):
                # v10.1: 下载失败帧重试通道（image_url 保留时按 URL 重下）
                if frame.image_url:
                    retry_dir = os.path.join(str(DATA_DIR), "carousel_images",
                                             result.app_name)
                    _retry_download_frame(frame, retry_dir)
                if not frame.image_path or not os.path.exists(frame.image_path):
                    continue
            ocr_tasks.append((result, frame))

    vision_pending: List[Dict] = []
    if ocr_tasks:
        def _do_ocr(task):
            result, frame = task
            return result, frame, extract_text_from_image(frame.image_path)

        with ThreadPoolExecutor(max_workers=min(6, max(1, len(ocr_tasks)))) as ex:
            futures = [ex.submit(_do_ocr, t) for t in ocr_tasks]
            for fut in as_completed(futures):
                try:
                    result, frame, ocr = fut.result()
                except Exception as e:
                    print(f"    ⚠️ OCR 线程异常: {e}")
                    continue
                if ocr.get("error"):
                    print(f"    帧{frame.frame_index} OCR错误: {ocr['error']}")
                    continue
                frame.ocr_text = ocr["text"]
                frame.ocr_confidence = ocr["confidence"]
                frame.needs_vision_verify = ocr["needs_vision_verify"]
                text_preview = (ocr.get("text", "") or "").strip().replace("\n", " ")[:40]
                print(f"    {result.app_name} 帧{frame.frame_index} OCR "
                      f"置信度={ocr['confidence']:.1f} text=\"{text_preview}\"")
                # 自动视觉校验（C-5）：用户开启 + 配了 key + 该帧 OCR 置信度低
                if with_vision and vision_available and ocr["needs_vision_verify"]:
                    # v10.3 修复: 携带 frame 引用——此前 OCR 线程按完成顺序
                    # append、回填却按帧原始顺序消费 idx，vision 结果会贴错帧
                    vision_pending.append({
                        "frame": frame,
                        "image_path": frame.image_path,
                        "ocr_text": frame.ocr_text,
                        "needs_vision_verify": True,
                    })

    # v10: 并发视觉校验（verify_batch，5 线程 + 图片 hash 缓存）
    if vision_pending:
        print(f"\n  并发视觉校验 {len(vision_pending)} 帧（缓存命中自动跳过）...")
        from vision_verify import verify_batch
        # verify_batch 按 items 里 needs_vision_verify=True 的项逐个调用；
        # 传入顺序即返回顺序（按输入序占位），配对安全
        vision_results = verify_batch([
            {k: v for k, v in item.items() if k != "frame"} for item in vision_pending
        ])
        # v10.3: 严格按 pending 的顺序配对回填（不再遍历全部帧靠 idx 猜）
        for item, vr in zip(vision_pending, vision_results):
            if vr is None:
                continue
            item["frame"].vision_result = vr

    # 5. 生成 Word（含 10 板块，v8）
    print(f"\n--- 第4步：生成 Word 报告 ---")
    if not output_name:
        output_name = f"公告广告监控报告_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    output_path = OUTPUT_DIR / f"{output_name}.docx"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # v7.4 新增：自动点评（统计型 + 趋势型 + 可选 LLM）
    from commentary_engine import generate_full_commentary
    commentary = generate_full_commentary(results, diffs=None, with_llm=with_llm_comment)
    if with_llm_comment:
        if commentary.get("llm"):
            print(f"  已启用 LLM 整页点评（{len(commentary['llm'])} 家 APP）")
        else:
            print(f"  ⚠️ --with-llm-comment 已指定但 VISION_API_KEY 未配置，自动降级为统计+趋势点评")

    # v8 阶段2：模型级文本/情感分析（可选，无 key 自动降级词典）
    if with_llm_analysis:
        from text_analysis import text_model_available
        if text_model_available():
            print("  已启用模型级文本/情感分析")
        else:
            print("  ⚠️ --with-llm-analysis 已指定但 VISION_API_KEY 未配置，降级为词典级情感")

    # v10.3: --with-video 实装（视频海报 OCR → ocr_combined）
    _ocr_video_posters(results, with_video)

    # v11: 广告位归一化 + 横向对比报告（单次模式，供 Word 板块 14）
    ad_slot_report, _ = _prepare_ad_slots(results)

    # v10.2 分析强化 E：源健康度（单次模式无 storage，仅本次成功率+失败分布）
    from crawl_health import build_source_health, render_health_summary
    health_report = build_source_health(results)

    # v10.5: 舆情异动预警（单次模式无上期快照，仅当期可判规则；失败不阻断）
    alert_report = None
    try:
        from alert_engine import build_alert_report, render_alert_summary
        alert_report = build_alert_report(
            results, extra_org_names=[c.name for c in app_configs.values()])
    except Exception as e:
        print(f"  ⚠️ 预警生成失败（不影响主流程）: {e}")

    word_path = create_word_report(
        results, str(output_path), str(FONTS_DIR),
        embed_fonts=True, with_trend=True,  # 单次跑也显示第 4 板块（无 diff 时显示"暂无基线"）
        commentary=commentary,
        health_report=health_report,
        alert_report=alert_report,
        ad_slot_report=ad_slot_report,
    )

    # v10.4: 广告图分享包（--share；失败不阻断主流程）
    share_paths = _do_share_export(results, share, share_formats, output_name)

    # 6. 汇总
    success = sum(1 for r in results if r.success)
    print()
    print("=" * 60)
    print(f"  ✅ 完成！")
    print(f"  成功：{success}/{len(results)} 个数据源")
    print(f"  {render_health_summary(health_report)}")
    if alert_report:
        from alert_engine import render_alert_summary
        print("  " + render_alert_summary(alert_report).replace("\n", "\n  "))
    print(f"  推荐产品：{sum(len(r.products) for r in results)} 个")
    print(f"  轮播广告帧：{sum(len(r.carousel_frames) for r in results)} 帧")
    print(f"  文字广告：{sum(len(r.text_ads) for r in results)} 条")
    print(f"  新闻：{sum(len(r.news) for r in results)} 篇")
    print(f"  帖子/讨论：{sum(len(r.posts) for r in results)} 条")
    print(f"  Word 报告：{word_path}")
    if share_paths.get("zip"):
        print(f"  分享 ZIP 包：{share_paths['zip']}")
    if share_paths.get("html"):
        print(f"  分享 HTML 画廊：{share_paths['html']}")
    if share_paths.get("cards"):
        print(f"  分享卡片：{len(share_paths['cards'])} 张（{os.path.dirname(share_paths['cards'][0])}）")
    print(f"  截图目录：{DATA_DIR / 'screenshots'}")
    print(f"  轮播图目录：{DATA_DIR / 'carousel_images'}")
    print("=" * 60)
    return word_path


# ============================================================
# 定向搜索模式（v10.5：复活 search_url 模板，站内搜索关键词 → 入库）
# ============================================================
def search_mode(keyword: str, headless: bool = True,
                db_path: str = "data/monitor.db", proxy: str = None):
    """定向搜索：按关键词在媒体/论坛/自媒体站内检索，结果入 sqlite。

    不生成 Word（定位是数据入库），终端给统计摘要；后续用
    ``--query --keyword <关键词>`` 做深度分析。
    """
    from app_registry import all_configs
    from search_collector import pick_search_sources, search_collect
    from storage import RunStorage, save_results_to_storage

    print()
    print("=" * 60)
    print(f"  app-home-monitor 定向搜索模式（v10.5）：『{keyword}』")
    print("=" * 60)

    configs = list(all_configs().values())
    targets = pick_search_sources(configs)
    if not targets:
        print("  ⚠️ 注册表中无支持定向搜索的源（需 media/forum/social 且带 search_url 模板）")
        return None
    print(f"  支持定向搜索的源：{len(targets)} 个（{', '.join(c.name for c in targets)}）")

    storage = RunStorage(db_path)
    run_id = storage.insert_run(f"search:{keyword}", note=f"v10.5 定向搜索,headless={headless}")
    print(f"  run_id: {run_id}")

    t0 = time.time()
    results = search_collect(configs, keyword, str(DATA_DIR),
                             headless=headless, proxy=proxy)
    print(f"  采集耗时: {time.time() - t0:.1f}s")

    counts = save_results_to_storage(storage, run_id, results)
    success = sum(1 for r in results if r.success)
    storage._get_conn().execute(
        "UPDATE runs SET success_count=?, failure_count=?, duration_sec=? WHERE id=?",
        (success, len(results) - success, time.time() - t0, run_id),
    )
    storage._get_conn().commit()

    # v10.5: 搜索结果直接过预警规则（负面集中度/降级源）
    try:
        from alert_engine import build_alert_report, render_alert_summary
        alert_report = build_alert_report(results)
    except Exception:
        alert_report = None

    print()
    print("=" * 60)
    print(f"  ✅ 定向搜索完成！")
    print(f"  源成功：{success}/{len(results)}")
    print(f"  命中新闻：{counts.get('news', 0)} 篇 / 帖子：{counts.get('posts', 0)} 条")
    if alert_report:
        print("  " + render_alert_summary(alert_report).replace("\n", "\n  "))
    print(f"  数据库：{db_path}")
    print(f"  💡 下一步：python scripts/run.py --query --keyword {keyword} 看深度分析")
    print("=" * 60)
    storage.close()
    return run_id


# ============================================================
# 增量采集模式（写 sqlite + 出 diff Word）
# ============================================================
def collect_mode(apps_spec: str, headless: bool = True,
                 db_path: str = "data/monitor.db", output_name: str = None,
                 with_vision: bool = False,
                 with_llm_comment: bool = False,
                 with_llm_analysis: bool = False,
                 with_video: bool = False,
                 proxy: str = None,
                 share: bool = False,
                 share_formats: str = "zip,html"):
    """增量模式：爬取 → 写 sqlite → diff → 出 Word

    Args:
        apps_spec: APP规格
        headless: 无头模式
        db_path: sqlite 路径
        output_name: Word 输出名
        with_vision: 自动视觉校验
        with_llm_comment: 自动点评启用 LLM 整页点评（v7.4 新增）
        with_video: v10.3 实装（视频海报 OCR → ocr_combined）
        proxy: v10.2 爬取强化 B：代理地址（None 不启用）
        share: v10.4：跑完后生成广告图分享包
        share_formats: v10.4：分享格式（zip/html/card 逗号组合或 all）
    """
    from storage import RunStorage, save_results_to_storage
    from diff_engine import diff_recent, summarize_diffs
    from word_exporter import create_word_report
    from collector import collect_sources
    from ocr_extractor import extract_text_from_image
    from vision_verify import is_vision_available, verify_image
    from app_registry import resolve_sources

    print()
    print("=" * 60)
    print("  app-home-monitor 增量采集模式")
    print("=" * 60)

    storage = RunStorage(db_path)
    print(f"\n  数据库：{db_path}")

    # 1. 解析数据源（v8）
    app_configs = resolve_sources(apps_spec)
    if not app_configs:
        from errors import raise_friendly, ErrorCode
        raise_friendly(ErrorCode.APP_NOT_FOUND, detail=f"输入: {apps_spec}")
    print(f"  数据源：{len(app_configs)} 个")

    # 2. 创建 run 记录
    t0 = time.time()
    run_id = storage.insert_run(apps_spec, note=f"apps_spec={apps_spec},headless={headless}")
    print(f"  run_id: {run_id}")

    # 3. 采集（按 source_type 分派；v10.2 代理透传）
    print(f"\n--- 采集 ---")
    if proxy:
        print(f"  🌐 代理: {proxy}")
    results = collect_sources(app_configs, str(DATA_DIR), headless=headless, proxy=proxy)

    # 4. OCR（v10.1 并发 + 失败帧重试）
    print(f"\n--- OCR（并发）---")
    vision_available = is_vision_available()
    from concurrent.futures import ThreadPoolExecutor, as_completed
    ocr_tasks: List[tuple] = []
    for result in results:
        for frame in result.carousel_frames:
            if not frame.image_path or not os.path.exists(frame.image_path):
                if frame.image_url:
                    _retry_download_frame(frame, os.path.join(str(DATA_DIR), "carousel_images",
                                                              result.app_name))
                if not frame.image_path or not os.path.exists(frame.image_path):
                    continue
            ocr_tasks.append((result, frame))

    vision_pending: List[Dict] = []
    if ocr_tasks:
        def _do_ocr(task):
            result, frame = task
            return result, frame, extract_text_from_image(frame.image_path)

        with ThreadPoolExecutor(max_workers=min(6, max(1, len(ocr_tasks)))) as ex:
            futures = [ex.submit(_do_ocr, t) for t in ocr_tasks]
            for fut in as_completed(futures):
                try:
                    result, frame, ocr = fut.result()
                except Exception:
                    continue
                if ocr.get("error"):
                    continue
                frame.ocr_text = ocr["text"]
                frame.ocr_confidence = ocr["confidence"]
                frame.needs_vision_verify = ocr["needs_vision_verify"]
                if with_vision and vision_available and ocr["needs_vision_verify"]:
                    # v10.3 修复: 携带 frame 引用防回填错位（同单次模式）
                    vision_pending.append({
                        "frame": frame,
                        "image_path": frame.image_path,
                        "ocr_text": frame.ocr_text,
                        "needs_vision_verify": True,
                    })

    # v10: 并发视觉校验（verify_batch）
    if vision_pending:
        print(f"  并发视觉校验 {len(vision_pending)} 帧（缓存命中自动跳过）...")
        from vision_verify import verify_batch
        vision_results = verify_batch([
            {k: v for k, v in item.items() if k != "frame"} for item in vision_pending
        ])
        for item, vr in zip(vision_pending, vision_results):
            if vr is None:
                continue
            item["frame"].vision_result = vr

    # 5. 入库
    print(f"\n--- 入库 ---")
    # v10.3: --with-video 实装（视频海报 OCR → ocr_combined，入库前填充）
    _ocr_video_posters(results, with_video)
    # v11: 广告位归一化（先于入库，保证 ad_slots 与报告同源）
    ad_slot_report, _ = _prepare_ad_slots(results)
    save_results_to_storage(storage, run_id, results)
    # v10.2 源健康度：逐源状态入库（供连续失败/成功率历史回看）
    try:
        from crawl_health import build_status_records
        n_status = storage.insert_source_status(run_id, build_status_records(results))
        print(f"  源状态入库: {n_status} 条")
    except Exception as e:
        print(f"  ⚠️ 源状态入库失败（不影响主流程）: {e}")
    success = sum(1 for r in results if r.success)
    failure = len(results) - success
    storage._get_conn().execute(
        "UPDATE runs SET success_count=?, failure_count=?, duration_sec=?, word_path=? WHERE id=?",
        (success, failure, time.time() - t0, "", run_id),
    )
    storage._get_conn().commit()
    print(f"  写入 {success} 成功 / {failure} 失败")

    # 6. 计算 diff（与上一次同 apps_spec 的 run）
    print(f"\n--- Diff ---")
    all_diffs = []
    for app_key in app_configs:
        d = diff_recent(storage, app_key)
        all_diffs.extend(d)
    summary = summarize_diffs(all_diffs)
    print(f"  本次变化：{len(all_diffs)} 项（{summary}）")

    # 7. 出 Word（含 diff + 趋势图）
    if not output_name:
        output_name = f"公告广告监控报告_增量_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    output_path = OUTPUT_DIR / f"{output_name}.docx"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    # 列出最近 5 次 run
    runs = storage.list_runs(limit=5)

    # v7.4 新增：自动点评（统计型 + 趋势型 + 可选 LLM）
    from commentary_engine import generate_full_commentary
    commentary = generate_full_commentary(results, diffs=all_diffs, with_llm=with_llm_comment)
    if with_llm_comment:
        if commentary.get("llm"):
            print(f"  已启用 LLM 整页点评（{len(commentary['llm'])} 家 APP）")
        else:
            print(f"  ⚠️ --with-llm-comment 已指定但 VISION_API_KEY 未配置，自动降级为统计+趋势点评")

    # v10.2 分析强化 E/F：源健康度（含历史回看）+ 广告强度多期趋势
    from crawl_health import build_source_health, render_health_summary
    health_report = build_source_health(results, storage=storage)
    intensity_trend_report = None
    try:
        from competitor_comparator import intensity_trend
        intensity_trend_report = intensity_trend(storage, max_runs=8)
    except Exception as e:
        print(f"  ⚠️ 强度趋势计算失败（不影响主流程）: {e}")

    # v10.5: 舆情异动预警（对比 DB 上期快照；失败不阻断）
    alert_report = None
    try:
        from alert_engine import (build_alert_report, render_alert_summary,
                                  prev_snapshot_from_storage)
        prev = prev_snapshot_from_storage(storage, exclude_run_id=run_id)
        alert_report = build_alert_report(
            results, prev_snapshot=prev,
            extra_org_names=[c.name for c in app_configs.values()])
    except Exception as e:
        print(f"  ⚠️ 预警生成失败（不影响主流程）: {e}")

    word_path = create_word_report(
        results, str(output_path), str(FONTS_DIR),
        embed_fonts=True, with_trend=True,
        diffs=all_diffs, storage=storage, runs=runs,
        commentary=commentary,
        health_report=health_report,
        intensity_trend_report=intensity_trend_report,
        alert_report=alert_report,
        ad_slot_report=ad_slot_report,
    )

    # 8. 更新 word_path 到 run
    storage._get_conn().execute(
        "UPDATE runs SET word_path=? WHERE id=?",
        (str(word_path), run_id),
    )
    storage._get_conn().commit()

    # v10.4: 广告图分享包（--share；失败不阻断主流程）
    share_paths = _do_share_export(results, share, share_formats, output_name)

    # 9. 汇总
    print()
    print("=" * 60)
    print(f"  ✅ 增量完成！")
    print(f"  run_id: {run_id}")
    print(f"  变化：{len(all_diffs)} 项")
    print(f"  {render_health_summary(health_report)}")
    if alert_report:
        from alert_engine import render_alert_summary
        print("  " + render_alert_summary(alert_report).replace("\n", "\n  "))
    print(f"  Word 报告：{word_path}")
    if share_paths.get("zip"):
        print(f"  分享 ZIP 包：{share_paths['zip']}")
    if share_paths.get("html"):
        print(f"  分享 HTML 画廊：{share_paths['html']}")
    if share_paths.get("cards"):
        print(f"  分享卡片：{len(share_paths['cards'])} 张（{os.path.dirname(share_paths['cards'][0])}）")
    print(f"  数据库：{db_path}")
    print("=" * 60)
    return word_path


# ============================================================
# 交互模式
# ============================================================
def interactive_mode():
    """交互模式（v9 重构）：对话式分步引导 + 帮助提示 + 失败兜底

    流程：
      Step 1 → 选择范围（关键字 / 类别 / 套餐 / 自定义）
      Step 2 → 选择浏览器模式（无头/有头）
      Step 3 → 选择附加能力（视觉校验 / LLM 点评 / 模型级情感）
      Step 4 → 展示进度 + 失败兜底提示
    """
    from app_registry import BEGINNER_PRESET

    # 类别别名：用户输入"基金销售"或"理财"等都映射到 canonical 类别名
    # 若 CATEGORY_ORDER 中找不到，自动降级为直接当 spec 用
    CATEGORY_ALIASES = {
        "基金销售": "基金销售", "基金": "基金销售",
        "银行": "银行", "商业银行": "银行",
        "券商": "券商", "证券": "券商",
        "保险": "保险",
        "期货": "期货",
        "第三方销售": "第三方销售", "三方": "第三方销售",
        "互联网理财": "互联网理财", "互金": "互联网理财",
        "财富管理": "财富管理", "财管": "财富管理",
        "全量机构": "full_market", "核心全量": "full_market", "full_market": "full_market",
    }

    print()
    print("┌" + "─" * 58 + "┐")
    print("│  金融 APP 公告广告监控 · 交互模式（v9 重构）             │")
    print("└" + "─" * 58 + "┘")
    print()
    print("💡 我能帮你做的事：")
    print("   · 跑预设套餐（小白套餐 / 第三方销售）")
    print("   · 选具体 APP（一或多家用逗号分隔）")
    print("   · 按类别批量跑（基金销售 / 银行 / 券商 …）")
    print("   · 全部 APP 一次跑完（all）")
    print()

    # ===== Step 1: 范围选择 =====
    print("─" * 60)
    print("📦 Step 1/3 · 选择监控范围")
    print("─" * 60)
    print()
    try:
        from app_registry import source_stats, get_full_market_apps
        _total_sources = source_stats()["total"]
        _full_market_count = len(get_full_market_apps())
    except Exception:
        _total_sources, _full_market_count = "全部", "核心"
    print("   (A) 🚀 小白套餐  —— 8 家主流 APP，3-8 分钟")
    print("   (B) 📂 按类别    —— 输入基金销售 / 银行 / 券商 等")
    print("   (C) 🎯 自定义    —— 输入 APP 名，逗号分隔")
    print(f"   (D) 🌐 全部      —— {_total_sources} 个数据源全跑（耗时以小时计）")
    print(f"   (E) 💼 全量机构  —— {_full_market_count} 家（第三方销售+券商+银行）")
    print()

    # 同时给出小抄（可直接复制的命令）
    print("   📋 等价命令（也可直接复制到命令行运行）：")
    print("       python scripts/run.py --preset beginner")
    print("       python scripts/run.py --apps 基金销售")
    print("       python scripts/run.py --apps \"天天基金,京东金融\"")
    print("       python scripts/run.py --preset full_market")
    print("       python scripts/run.py --apps all")
    print()

    while True:
        spec = input("   ⇒ 输入 A/B/C/D 或直接贴 apps 参数: ").strip()
        if not spec:
            print("   （空输入 → 默认 A 小白套餐）")
            spec = "A"
        norm = spec.lower()
        if norm in ("a", "推荐", "beginner", "1"):
            apps_spec = ",".join(BEGINNER_PRESET)
            print(f"   ✅ 已选：小白套餐（{len(BEGINNER_PRESET)} 家）")
            break
        if norm in ("d", "all", "全部", "4"):
            apps_spec = "all"
            print(f"   ✅ 已选：全部数据源（{_total_sources} 个，耗时以小时计）")
            break
        if norm in ("e", "5", "full_market", "全量机构", "核心全量"):
            apps_spec = "full_market"
            print(f"   ✅ 已选：全量机构（{_full_market_count} 家，第三方销售+券商+银行）")
            break
        if norm in ("b", "2"):
            cat = input("   ⇒ 输入类别名（如「基金销售」/「银行」/「券商」）: ").strip()
            cat_norm = CATEGORY_ALIASES.get(cat, cat)
            apps_spec = cat_norm
            print(f"   ✅ 已选：类别「{cat}」（内部键 {cat_norm}）")
            break
        if norm in ("c", "3"):
            apps_spec = input("   ⇒ 输入 APP 名（逗号分隔，如「天天基金,京东金融」）: ").strip()
            if not apps_spec:
                print("   ⚠️ 不能为空，回退到小白套餐")
                apps_spec = ",".join(BEGINNER_PRESET)
            else:
                print(f"   ✅ 已选：{apps_spec}")
            break
        # 兜底：用户贴了完整的 apps 字符串
        if any(c in spec for c in (",", "，")) or spec in CATEGORY_ALIASES:
            apps_spec = CATEGORY_ALIASES.get(spec, spec)
            print(f"   ✅ 识别为自定义/类别 → {apps_spec}")
            break
        print(f"   ❌ 「{spec}」无法识别，请输入 A/B/C/D 或贴正确的 APP 名")

    # ===== Step 2: 浏览器模式 =====
    print()
    print("─" * 60)
    print("🖥  Step 2/3 · 浏览器模式")
    print("─" * 60)
    print("   (Y) 无头模式（默认，后台跑，不弹窗）")
    print("   (N) 有头模式（看得到 Chromium 窗口，便于调试反爬）")
    print()
    headless_input = input("   ⇒ 无头模式? (Y/n): ").strip().lower()
    headless = headless_input not in ("n", "no", "否")
    print(f"   ✅ 已选：{'无头' if headless else '有头'}模式")

    # ===== Step 3: 附加能力 =====
    print()
    print("─" * 60)
    print("🧠 Step 3/3 · 附加能力（可选，直接回车跳到全默认）")
    print("─" * 60)
    print("   · with-vision         低置信度帧调视觉模型复核广告语")
    print("   · with-llm-comment    LLM 整页一句话点评（需 VISION_API_KEY）")
    print("   · with-llm-analysis   模型级情感分析（需 VISION_API_KEY）")
    print("   · share               广告图分享包（ZIP+HTML 画廊，v10.4）")
    print()
    extras = input("   ⇒ 输入逗号分隔的开关名（留空跳过）: ").strip().lower()
    with_vision = "vision" in extras
    with_llm_comment = "llm-comment" in extras or "llm_comment" in extras
    with_llm_analysis = "llm-analysis" in extras or "llm_analysis" in extras
    share = "share" in extras  # v10.4

    flags = []
    if with_vision: flags.append("--with-vision")
    if with_llm_comment: flags.append("--with-llm-comment")
    if with_llm_analysis: flags.append("--with-llm-analysis")
    if share: flags.append("--share")
    flag_text = ("+ " + " ".join(flags)) if flags else "+ （默认）"
    print(f"   ✅ 已选：{flag_text}")

    # ===== 启动前提示 =====
    print()
    print("─" * 60)
    print("🚀 启动")
    print("─" * 60)
    print(f"   范围 : {apps_spec}")
    print(f"   模式 : {'无头' if headless else '有头'}")
    print(f"   附加 : {flag_text}")
    print()
    print("   进度会按采集→OCR→点评→生成 Word 4 步展示。")
    print("   中途遇错会给你人话解释 + 下一步建议，不用看堆栈。")
    print()

    return run_scrape_and_export(
        apps_spec,
        headless=headless,
        with_vision=with_vision,
        with_llm_comment=with_llm_comment,
        with_llm_analysis=with_llm_analysis,
        # v10.3 修复: 交互模式此前丢 proxy（MONITOR_PROXY 环境变量形同虚设）
        proxy=os.environ.get("MONITOR_PROXY") or None,
        # v10.4: 分享开关透传
        share=share,
    )


if __name__ == "__main__":
    main()
