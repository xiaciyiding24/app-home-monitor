# -*- coding: utf-8 -*-
"""
diff_engine.py - 两次爬取之间的 diff 算法

支持的 diff 类型：
- frame_added       新增轮播帧
- frame_removed     消失轮播帧
- text_changed      同一帧号广告语变化
- product_added     新增推荐产品
- product_removed   消失推荐产品
- module_added      新增页面模块（v7.5）
- module_removed    消失页面模块（v7.5）
- module_changed    页面模块跳转地址变化（v7.5）

对比策略：
- frames 用 (app_key, frame_index) 作为唯一键
- text_changed 用 ocr_text 变化判断（lowercase trim）
- products 用 (app_key, name) 作为唯一键
- modules 用 (app_key, kind, label) 作为唯一键；link_url 变化记 module_changed
"""

from __future__ import annotations
import difflib
from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple

from storage import RunStorage


# 页面模块类型中文名（用于 diff 文案）
_MODULE_KIND_CN = {
    "nav": "导航",
    "card": "卡片",
    "entry": "活动入口",
    "tab": "标签页",
}

# 变化类型中文名 —— 唯一真源（v7.5 / v8）
# 此前 diff_engine.render_trend_text / word_exporter / commentary_engine 各存一份，
# 新增 diff 类型时必然漏改某一处，Word 报告就会直接吐出英文 key。现统一从这里取。
CHANGE_TYPE_CN = {
    "frame_added": "新增轮播帧",
    "frame_removed": "消失轮播帧",
    "text_changed": "广告语变化",
    "product_added": "新增产品",
    "product_removed": "消失产品",
    "module_added": "新增页面模块",
    "module_removed": "消失页面模块",
    "module_changed": "页面模块跳转变化",
    # ===== v8 多数据源变化类型 =====
    "news_added": "新增新闻",
    "news_removed": "消失新闻",
    "news_changed": "新闻内容变化",
    "post_added": "新增帖子",
    "post_removed": "消失帖子",
    "post_hot_changed": "帖子热度变化",
    "text_ad_added": "新增文字广告",
    "text_ad_removed": "消失文字广告",
    "text_ad_changed": "文字广告文案变化",
    "video_added": "新增视频广告",
    "video_removed": "消失视频广告",
    "video_changed": "视频广告内容变化",
    # v10 新增类型
    "frame_image_changed": "广告图素材更换",   # 同位置图变了（文案未变）
}

# 舆论热度变化阈值：回复/浏览数增幅超 20% 且绝对值超 100 判定"热度变化"
HOT_THRESHOLD_RATIO = 0.2
HOT_THRESHOLD_ABS = 100


@dataclass
class DiffItem:
    app_key: str
    app_name: str
    change_type: str
    detail: str
    payload: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def diff_runs(storage: RunStorage, base_run_id: int, new_run_id: int,
              apps_filter: Optional[List[str]] = None) -> List[DiffItem]:
    """对比 base 与 new 两次爬取的差异

    Args:
        storage: RunStorage 实例
        base_run_id: 基线 run_id
        new_run_id:  新 run_id
        apps_filter: 只对比指定 app_key；None 全部

    Returns:
        list[DiffItem]
    """
    diffs: List[DiffItem] = []

    # Validate run IDs exist
    # v10.3 修复: 改用 get_run 精确查询——此前 list_runs(limit=1000) 拉全量
    # run 列表做集合判断，历史 run 超过 1000 条后（每日 1 次约 3 年）
    # 合法 run_id 会被误判"不存在"直接 raise
    if storage.get_run(base_run_id) is None:
        raise ValueError(f"base_run_id {base_run_id} 不存在")
    if storage.get_run(new_run_id) is None:
        raise ValueError(f"new_run_id {new_run_id} 不存在")

    # 收集 app 列表（从 frames + products + modules 三个数据源都取）
    base_frames = storage.get_frames(base_run_id)
    new_frames = storage.get_frames(new_run_id)
    base_products = storage.get_products(base_run_id)
    new_products = storage.get_products(new_run_id)
    base_modules = storage.get_modules(base_run_id)
    new_modules = storage.get_modules(new_run_id)

    # v8 多数据源：news / posts / text_ads / videos
    base_news = _get_table(storage, base_run_id, "news")
    new_news = _get_table(storage, new_run_id, "news")
    base_posts = _get_table(storage, base_run_id, "posts")
    new_posts = _get_table(storage, new_run_id, "posts")
    base_ads = _get_table(storage, base_run_id, "text_ads")
    new_ads = _get_table(storage, new_run_id, "text_ads")
    base_videos = _get_table(storage, base_run_id, "videos")
    new_videos = _get_table(storage, new_run_id, "videos")

    base_apps = {f["app_key"]: f["app_name"] for f in base_frames}
    new_apps = {f["app_key"]: f["app_name"] for f in new_frames}
    base_apps.update({p["app_key"]: p["app_name"] for p in base_products})
    new_apps.update({p["app_key"]: p["app_name"] for p in new_products})
    # BUG FIX: 模块表只有 app_key 没有 app_name，若仅靠模块建 entry 会丢中文名
    # 这里不再用模块建 entry（frame/product 才是 app_name 真实来源），
    # 但要把模块里的 app_key 合并进 all_apps 集合，避免漏 app
    module_only_base_keys = {m["app_key"] for m in base_modules} - set(base_apps.keys())
    module_only_new_keys = {m["app_key"] for m in new_modules} - set(new_apps.keys())
    # v7.4 BUG FIX: 兜底用 app_registry 查中文名而不是用 key
    try:
        from app_registry import get_app
        for k in module_only_base_keys:
            try:
                base_apps[k] = get_app(k).name
            except KeyError:
                base_apps[k] = k  # 真没注册时降级
        for k in module_only_new_keys:
            try:
                new_apps[k] = get_app(k).name
            except KeyError:
                new_apps[k] = k
    except ImportError:
        # app_registry 不可用时降级
        base_apps.update({k: k for k in module_only_base_keys})
        new_apps.update({k: k for k in module_only_new_keys})

    # v8 多数据源 app 集合（source_key 追加）
    base_apps.update({n["source_key"]: n["source_name"] for n in base_news})
    new_apps.update({n["source_key"]: n["source_name"] for n in new_news})
    base_apps.update({p["source_key"]: p["source_name"] for p in base_posts})
    new_apps.update({p["source_key"]: p["source_name"] for p in new_posts})
    base_apps.update({a["source_key"]: a["source_name"] for a in base_ads})
    new_apps.update({a["source_key"]: a["source_name"] for a in new_ads})
    base_apps.update({v["source_key"]: v["source_name"] for v in base_videos})
    new_apps.update({v["source_key"]: v["source_name"] for v in new_videos})

    all_apps = {**base_apps, **new_apps}

    # v10.3 性能: 循环外按 app_key 预构建帧索引（此前每 app 全量过滤 = O(apps×rows)）
    from collections import defaultdict
    base_frames_by_app = defaultdict(list)
    for f in base_frames:
        base_frames_by_app[f["app_key"]].append(f)
    new_frames_by_app = defaultdict(list)
    for f in new_frames:
        new_frames_by_app[f["app_key"]].append(f)

    for app_key, app_name in all_apps.items():
        if apps_filter and app_key not in apps_filter:
            continue

        b_frames = base_frames_by_app.get(app_key, [])
        n_frames = new_frames_by_app.get(app_key, [])

        # 帧 diff
        b_idx = {f["frame_index"]: f for f in b_frames}
        n_idx = {f["frame_index"]: f for f in n_frames}
        for idx in n_idx:
            if idx not in b_idx:
                # v10: 换序降误报 — 新帧素材与基线其他位置相同 → 疑似轮播换序
                n_img = (n_idx[idx].get("image_hash") or "").strip()
                reorder_hint = ""
                if n_img:
                    for b_f in b_frames:
                        if (b_f.get("image_hash") or "").strip() == n_img:
                            reorder_hint = "（素材与基线其他帧相同，疑似轮播换序）"
                            break
                diffs.append(DiffItem(
                    app_key=app_key, app_name=app_name,
                    change_type="frame_added",
                    detail=f"新增第 {idx} 帧：{n_idx[idx].get('ocr_text', '')[:30]}{reorder_hint}",
                    payload={"frame_index": idx, "ocr_text": n_idx[idx].get("ocr_text", ""),
                             "reorder": bool(reorder_hint)},
                ))
        for idx in b_idx:
            if idx not in n_idx:
                diffs.append(DiffItem(
                    app_key=app_key, app_name=app_name,
                    change_type="frame_removed",
                    detail=f"消失第 {idx} 帧",
                    payload={"frame_index": idx, "ocr_text": b_idx[idx].get("ocr_text", "")},
                ))
            else:
                # 同 frame_index，对比文案
                b_text = (b_idx[idx].get("ocr_text") or "").strip().lower()
                n_text = (n_idx[idx].get("ocr_text") or "").strip().lower()
                b_img = (b_idx[idx].get("image_hash") or "").strip()
                n_img = (n_idx[idx].get("image_hash") or "").strip()
                # v10: OCR 抖动防误报 — 相似度 ≥0.8 视为同一文案（空格/标点抖动不算变化）
                text_changed = False
                if b_text != n_text:
                    if not b_text or not n_text:
                        text_changed = True  # 空文本 ↔ 非空转换（此前漏检）
                    else:
                        ratio = difflib.SequenceMatcher(None, b_text, n_text).ratio()
                        text_changed = ratio < 0.8
                if text_changed:
                    diffs.append(DiffItem(
                        app_key=app_key, app_name=app_name,
                        change_type="text_changed",
                        detail=f"第 {idx} 帧文案变化：{b_idx[idx].get('ocr_text', '')[:30]} → {n_idx[idx].get('ocr_text', '')[:30]}",
                        payload={
                            "frame_index": idx,
                            "before": b_idx[idx].get("ocr_text", ""),
                            "after": n_idx[idx].get("ocr_text", ""),
                        },
                    ))
                elif (b_img and n_img and b_img != n_img):
                    # v10: 同位置素材更换（图变了文案没变 → 素材替换）
                    diffs.append(DiffItem(
                        app_key=app_key, app_name=app_name,
                        change_type="frame_image_changed",
                        detail=f"第 {idx} 帧广告图素材更换（文案未变）",
                        payload={"frame_index": idx,
                                 "before_hash": b_img, "after_hash": n_img},
                    ))

        # 产品 diff
        # BUG FIX(v7.5-17): 这里曾按 app 各查一次库（storage.get_products(run_id, app_key)），
        # 但 base_products / new_products 在函数开头已全量取过。--apps all（151 家）
        # 时白白多打 302 条 SQL。改为内存切片，与上面 frames 的写法保持一致。
        b_products = [p for p in base_products if p["app_key"] == app_key]
        n_products = [p for p in new_products if p["app_key"] == app_key]
        b_names = {p["name"]: p for p in b_products}
        n_names = {p["name"]: p for p in n_products}
        for name in n_names:
            if name not in b_names:
                diffs.append(DiffItem(
                    app_key=app_key, app_name=app_name,
                    change_type="product_added",
                    detail=f"新增产品：{name}（{n_names[name].get('type', '')}）",
                    payload={"name": name, "type": n_names[name].get("type", "")},
                ))
        for name in b_names:
            if name not in n_names:
                diffs.append(DiffItem(
                    app_key=app_key, app_name=app_name,
                    change_type="product_removed",
                    detail=f"消失产品：{name}",
                    payload={"name": name},
                ))

        # 页面模块 diff（v7.5 新增能力）
        # 此前 base_modules / new_modules 在函数开头取了却从未参与比对，
        # 而模块文档与 commentary_engine.type_names 都宣称支持 module_changed ——
        # 导航改名、活动入口上下线这类运营核心变化实际一条都产不出来。
        # 键设计：(kind, label) 标识"同一个模块"，link_url 变化算 module_changed。
        b_modules = [m for m in base_modules if m["app_key"] == app_key]
        n_modules = [m for m in new_modules if m["app_key"] == app_key]
        b_mod = {(m.get("kind", ""), m.get("label", "")): m for m in b_modules}
        n_mod = {(m.get("kind", ""), m.get("label", "")): m for m in n_modules}

        for key in n_mod:
            if key not in b_mod:
                kind, label = key
                diffs.append(DiffItem(
                    app_key=app_key, app_name=app_name,
                    change_type="module_added",
                    detail=f"新增页面模块：{label}（{_MODULE_KIND_CN.get(kind, kind)}）",
                    payload={"kind": kind, "label": label,
                             "link_url": n_mod[key].get("link_url", "")},
                ))
        for key in b_mod:
            if key not in n_mod:
                kind, label = key
                diffs.append(DiffItem(
                    app_key=app_key, app_name=app_name,
                    change_type="module_removed",
                    detail=f"消失页面模块：{label}（{_MODULE_KIND_CN.get(kind, kind)}）",
                    payload={"kind": kind, "label": label,
                             "link_url": b_mod[key].get("link_url", "")},
                ))
        # 同名同类但跳转地址变了 → 入口被改指向（常见于活动换期）
        for key in n_mod:
            if key not in b_mod:
                continue
            b_url = (b_mod[key].get("link_url") or "").strip()
            n_url = (n_mod[key].get("link_url") or "").strip()
            if b_url != n_url:
                kind, label = key
                diffs.append(DiffItem(
                    app_key=app_key, app_name=app_name,
                    change_type="module_changed",
                    detail=f"模块「{label}」跳转地址变化：{b_url or '（空）'} → {n_url or '（空）'}",
                    payload={"kind": kind, "label": label,
                             "before": b_url, "after": n_url},
                ))

    # ===== v8 多数据源 diff（news / posts / text_ads / videos）=====
    # news: (source_key, content_hash)
    b_news_idx = {(n["source_key"], n["content_hash"]): n for n in base_news}
    n_news_idx = {(n["source_key"], n["content_hash"]): n for n in new_news}
    for key in n_news_idx:
        src_key, chash = key
        if key not in b_news_idx:
            diffs.append(DiffItem(
                app_key=src_key, app_name=n_news_idx[key].get("source_name", src_key),
                change_type="news_added",
                detail=f"新增新闻：{n_news_idx[key].get('title', '')[:40]}",
                payload={"title": n_news_idx[key].get("title", ""), "url": n_news_idx[key].get("url", "")},
            ))
        else:
            b_sum = (b_news_idx[key].get("summary") or "").strip()
            n_sum = (n_news_idx[key].get("summary") or "").strip()
            if b_sum and n_sum and b_sum != n_sum:
                diffs.append(DiffItem(
                    app_key=src_key, app_name=n_news_idx[key].get("source_name", src_key),
                    change_type="news_changed",
                    detail=f"新闻内容变化：{n_news_idx[key].get('title', '')[:30]}",
                    payload={"title": n_news_idx[key].get("title", ""), "before": b_sum[:50], "after": n_sum[:50]},
                ))
    for key in b_news_idx:
        if key not in n_news_idx:
            src_key, chash = key
            diffs.append(DiffItem(
                app_key=src_key, app_name=b_news_idx[key].get("source_name", src_key),
                change_type="news_removed",
                detail=f"消失新闻：{b_news_idx[key].get('title', '')[:40]}",
                payload={"title": b_news_idx[key].get("title", "")},
            ))

    # posts: (source_key, content_hash)；热度变化 post_hot_changed
    b_post_idx = {(p["source_key"], p["content_hash"]): p for p in base_posts}
    n_post_idx = {(p["source_key"], p["content_hash"]): p for p in new_posts}
    for key in n_post_idx:
        src_key, chash = key
        if key not in b_post_idx:
            diffs.append(DiffItem(
                app_key=src_key, app_name=n_post_idx[key].get("source_name", src_key),
                change_type="post_added",
                detail=f"新增帖子：{n_post_idx[key].get('title', '')[:40]}",
                payload={"title": n_post_idx[key].get("title", ""), "url": n_post_idx[key].get("url", "")},
            ))
        else:
            # 热度变化判定
            b_hot = (b_post_idx[key].get("reply_count") or 0) + (b_post_idx[key].get("view_count") or 0)
            n_hot = (n_post_idx[key].get("reply_count") or 0) + (n_post_idx[key].get("view_count") or 0)
            delta = n_hot - b_hot
            # v10.3 修复: 基线热度为 0 的新帖（采集首轮 reply/view 尚为 0）此前被
            # b_hot > 0 短路，热度从 0 飙升也永远不报 post_hot_changed；
            # 现在 b_hot=0 时只要超过绝对阈值即报
            ratio_ok = ((delta / b_hot) > HOT_THRESHOLD_RATIO) if b_hot > 0 else True
            if delta > HOT_THRESHOLD_ABS and ratio_ok:
                diffs.append(DiffItem(
                    app_key=src_key, app_name=n_post_idx[key].get("source_name", src_key),
                    change_type="post_hot_changed",
                    detail=f"帖子热度变化：{n_post_idx[key].get('title', '')[:30]}（热度 {b_hot}→{n_hot}）",
                    payload={"title": n_post_idx[key].get("title", ""), "before": b_hot, "after": n_hot},
                ))
    for key in b_post_idx:
        if key not in n_post_idx:
            src_key, chash = key
            diffs.append(DiffItem(
                app_key=src_key, app_name=b_post_idx[key].get("source_name", src_key),
                change_type="post_removed",
                detail=f"消失帖子：{b_post_idx[key].get('title', '')[:40]}",
                payload={"title": b_post_idx[key].get("title", "")},
            ))

    # text_ads: (source_key, content_hash)
    b_ad_idx = {(a["source_key"], a["content_hash"]): a for a in base_ads}
    n_ad_idx = {(a["source_key"], a["content_hash"]): a for a in new_ads}
    for key in n_ad_idx:
        src_key, chash = key
        if key not in b_ad_idx:
            diffs.append(DiffItem(
                app_key=src_key, app_name=n_ad_idx[key].get("source_name", src_key),
                change_type="text_ad_added",
                detail=f"新增文字广告：{n_ad_idx[key].get('ad_text', '')[:30]}",
                payload={"ad_text": n_ad_idx[key].get("ad_text", "")},
            ))
        else:
            b_txt = (b_ad_idx[key].get("ad_text") or "").strip()
            n_txt = (n_ad_idx[key].get("ad_text") or "").strip()
            if b_txt and n_txt and b_txt != n_txt:
                diffs.append(DiffItem(
                    app_key=src_key, app_name=n_ad_idx[key].get("source_name", src_key),
                    change_type="text_ad_changed",
                    detail=f"文字广告变化：{b_txt[:20]} → {n_txt[:20]}",
                    payload={"before": b_txt, "after": n_txt},
                ))
    for key in b_ad_idx:
        if key not in n_ad_idx:
            src_key, chash = key
            diffs.append(DiffItem(
                app_key=src_key, app_name=b_ad_idx[key].get("source_name", src_key),
                change_type="text_ad_removed",
                detail=f"消失文字广告：{b_ad_idx[key].get('ad_text', '')[:30]}",
                payload={"ad_text": b_ad_idx[key].get("ad_text", "")},
            ))

    # videos: (source_key, video_url)
    b_video_idx = {(v["source_key"], v["video_url"]): v for v in base_videos}
    n_video_idx = {(v["source_key"], v["video_url"]): v for v in new_videos}
    for key in n_video_idx:
        src_key, vurl = key
        if key not in b_video_idx:
            diffs.append(DiffItem(
                app_key=src_key, app_name=n_video_idx[key].get("source_name", src_key),
                change_type="video_added",
                detail=f"新增视频广告：{n_video_idx[key].get('title', '')[:40]}",
                payload={"title": n_video_idx[key].get("title", ""), "video_url": vurl},
            ))
        else:
            # v10: 补 video_changed 死类型 — 同视频对比标题/文字内容
            b_title = (b_video_idx[key].get("title") or "").strip()
            n_title = (n_video_idx[key].get("title") or "").strip()
            b_txt = (b_video_idx[key].get("ocr_combined") or "").strip()
            n_txt = (n_video_idx[key].get("ocr_combined") or "").strip()
            changed = False
            if b_title and n_title and b_title != n_title:
                changed = True
            elif b_txt and n_txt and b_txt != n_txt:
                ratio = difflib.SequenceMatcher(None, b_txt.lower(), n_txt.lower()).ratio()
                changed = ratio < 0.8
            if changed:
                diffs.append(DiffItem(
                    app_key=src_key, app_name=n_video_idx[key].get("source_name", src_key),
                    change_type="video_changed",
                    detail=f"视频广告内容变化：{n_video_idx[key].get('title', '')[:30]}",
                    payload={"video_url": vurl,
                             "before_title": b_title, "after_title": n_title},
                ))
    for key in b_video_idx:
        if key not in n_video_idx:
            src_key, vurl = key
            diffs.append(DiffItem(
                app_key=src_key, app_name=b_video_idx[key].get("source_name", src_key),
                change_type="video_removed",
                detail=f"消失视频广告：{b_video_idx[key].get('title', '')[:40]}",
                payload={"title": b_video_idx[key].get("title", "")},
            ))

    # 把 diffs 入库
    for d in diffs:
        storage.insert_diff(base_run_id, new_run_id, d.app_key,
                            d.change_type, d.payload)

    return diffs


def _get_table(storage: RunStorage, run_id: int, table: str) -> List[Dict[str, Any]]:
    """读取 v8 数据表（news/posts/text_ads/videos），表不存在返回空"""
    try:
        conn = storage._get_conn()
        rows = conn.execute(f"SELECT * FROM {table} WHERE run_id = ?", (run_id,)).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []


def diff_recent(storage: RunStorage, app_key: str) -> List[DiffItem]:
    """对单个 APP，取最近两次 run 做 diff

    Returns:
        list[DiffItem]；若 run 不足 2 次，返回空列表
    """
    runs = storage.list_runs(limit=10, app_key=app_key)
    if len(runs) < 2:
        return []
    new_run, base_run = runs[0], runs[1]
    return diff_runs(storage, base_run.id, new_run.id, apps_filter=[app_key])


def summarize_diffs(diffs: List[DiffItem]) -> Dict[str, int]:
    """按 change_type 统计数量"""
    summary: Dict[str, int] = {}
    for d in diffs:
        summary[d.change_type] = summary.get(d.change_type, 0) + 1
    return summary


def render_trend_text(diffs: List[DiffItem]) -> str:
    """生成可读的趋势文本（用于 Word 报告）"""
    if not diffs:
        return "（无变化，或首次采集无基线对比）"
    summary = summarize_diffs(diffs)
    lines = [f"本次共发现 {len(diffs)} 项变化："]
    for ct, n in summary.items():
        lines.append(f"  • {CHANGE_TYPE_CN.get(ct, ct)}: {n} 项")
    return "\n".join(lines)


# ============================================================================
# v10: 时间趋势分析（N-run 序列环比）
# ============================================================================


def diff_trend(storage: RunStorage, app_key: str,
               n_runs: int = 5) -> Dict[str, Any]:
    """v10: 多 run 时间序列趋势（帧数/产品数/主题热度环比）。

    Args:
        storage: RunStorage 实例
        app_key: 目标 app_key
        n_runs: 取最近 N 次 run

    Returns:
        {
            "app_key": str,
            "points": [{"run_id", "ts", "frame_count", "product_count",
                        "top_theme", "theme_count"}, ...]  # 时间升序
            "deltas": [{"from", "to", "frame_delta", "product_delta"}, ...]
            "highlights": List[str]
        }
    """
    runs = storage.list_runs(limit=max(n_runs, 2), app_key=app_key)
    points: List[Dict[str, Any]] = []

    try:
        from commentary_engine import _classify_text_by_keywords, _safe_text
    except ImportError:
        def _classify_text_by_keywords(t):
            return None
        def _safe_text(s):
            return (s or "").strip()

    for r in reversed(runs):  # 时间升序
        frames = storage.get_frames(r.id, app_key)
        products = storage.get_products(r.id, app_key)
        themes: Counter = Counter()
        for f in frames:
            th = _classify_text_by_keywords(_safe_text(f.get("ocr_text", "")))
            if th:
                themes[th] += 1
        points.append({
            "run_id": r.id,
            "ts": (r.ts or "")[:10],
            "frame_count": len(frames),
            "product_count": len(products),
            "top_theme": themes.most_common(1)[0][0] if themes else "",
            "theme_count": len(themes),
        })

    deltas: List[Dict[str, Any]] = []
    for i in range(1, len(points)):
        prev, cur = points[i - 1], points[i]
        deltas.append({
            "from": prev["ts"], "to": cur["ts"],
            "frame_delta": cur["frame_count"] - prev["frame_count"],
            "product_delta": cur["product_count"] - prev["product_count"],
            "theme_delta": cur["theme_count"] - prev["theme_count"],
        })

    highlights: List[str] = []
    if len(points) >= 2:
        first, last = points[0], points[-1]
        f_delta = last["frame_count"] - first["frame_count"]
        p_delta = last["product_count"] - first["product_count"]
        if f_delta > 0:
            highlights.append(f"轮播广告帧数较最早记录 +{f_delta}（{first['frame_count']}→{last['frame_count']}），投放素材在增加。")
        elif f_delta < 0:
            highlights.append(f"轮播广告帧数较最早记录 {f_delta}（{first['frame_count']}→{last['frame_count']}），投放素材在收缩。")
        if p_delta > 0:
            highlights.append(f"推荐产品数 +{p_delta}（{first['product_count']}→{last['product_count']}）。")
        if last.get("top_theme"):
            highlights.append(f"最近一次主推主题：「{last['top_theme']}」。")
    if not highlights:
        highlights.append("样本不足（不足 2 次 run），无法生成趋势结论。")

    return {
        "app_key": app_key,
        "points": points,
        "deltas": deltas,
        "highlights": highlights,
    }


if __name__ == "__main__":
    # 自测
    import os, tempfile
    from storage import RunStorage, FrameRecord, ProductRecord

    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db = f.name
    s = RunStorage(db)
    base = s.insert_run("base")
    new = s.insert_run("new")

    # base 有帧 1: "新年理财"
    s.insert_frame(base, FrameRecord(app_key="tiantian_fund", app_name="天天基金", frame_index=1, image_path="", ocr_text="新年理财"))
    s.insert_product(base, ProductRecord(app_key="tiantian_fund", app_name="天天基金", name="基金A"))

    # new 有帧 1 文案变化、帧 2 新增、产品 B 新增
    s.insert_frame(new, FrameRecord(app_key="tiantian_fund", app_name="天天基金", frame_index=1, image_path="", ocr_text="春季理财"))
    s.insert_frame(new, FrameRecord(app_key="tiantian_fund", app_name="天天基金", frame_index=2, image_path="", ocr_text="新品首发"))
    s.insert_product(new, ProductRecord(app_key="tiantian_fund", app_name="天天基金", name="基金A"))
    s.insert_product(new, ProductRecord(app_key="tiantian_fund", app_name="天天基金", name="基金B"))

    diffs = diff_runs(s, base, new)
    print(f"\nDiff items: {len(diffs)}")
    for d in diffs:
        print(f"  [{d.change_type}] {d.app_name}: {d.detail}")

    assert any(d.change_type == "text_changed" for d in diffs)
    assert any(d.change_type == "frame_added" for d in diffs)
    assert any(d.change_type == "product_added" for d in diffs)
    print("\n✅ diff_engine self-test passed")
    s.close()
    os.unlink(db)
