# -*- coding: utf-8 -*-
"""
query_engine.py - 时间范围查询引擎（v8 → v10.6 增强）

从 storage 读取某时间段的数据，生成窗口对比报告（RangeReport）：
  1. runs 分布
  2. 窗口内新闻 / 帖子 / 文字广告 / 轮播帧（v10.5：--keyword 全文过滤）
  3. 各源聚合 + 人话要点
  4. v10.5 新增：机构曝光度排行（实体归因）/ 热帖榜（热度评分）/
     情感分布（词典级）/ 按源聚合表 —— analyze_range 一次算齐
  5. v10.6 新增：正则/模糊匹配（match_mode 参数）+ JSON/CSV/Excel 导出
"""

from __future__ import annotations
import csv
import io
import json
import os
import re
from collections import Counter
from typing import Dict, List, Optional, Any
from storage import RunStorage


def _match_keyword(items: List[dict], keyword: str, fields: List[str],
                   mode: str = "substring") -> List[dict]:
    """按关键词过滤条目（v10.6: 支持 substring/regex/fuzzy 三种模式）

    mode:
      - substring: 大小写不敏感子串匹配（默认，向后兼容）
      - regex: 正则表达式匹配（keyword 作为 pattern，re.IGNORECASE）
      - fuzzy: 模糊匹配（关键词按空格拆分，全部子串都命中才算匹配）
    """
    kw = (keyword or "").strip()
    if not kw:
        return items

    if mode == "regex":
        try:
            pat = re.compile(kw, re.IGNORECASE)
        except re.error:
            # 正则编译失败，降级为子串
            mode = "substring"
        if mode == "regex":
            out = []
            for it in items:
                text = " ".join(str(it.get(f, "") or "") for f in fields)
                if pat.search(text):
                    out.append(it)
            return out

    if mode == "fuzzy":
        parts = [p.lower() for p in kw.split() if p.strip()]
        if not parts:
            return items
        out = []
        for it in items:
            text = " ".join(str(it.get(f, "") or "") for f in fields).lower()
            if all(p in text for p in parts):
                out.append(it)
        return out

    # 默认 substring
    kw_lower = kw.lower()
    out = []
    for it in items:
        text = " ".join(str(it.get(f, "") or "") for f in fields).lower()
        if kw_lower in text:
            out.append(it)
    return out


class RangeReport:
    """窗口报告数据模型"""

    def __init__(self):
        self.since: Optional[str] = None
        self.until: Optional[str] = None
        self.runs: List = []
        self.news: List = []
        self.posts: List = []
        self.text_ads: List = []
        self.frames: List = []
        self.videos: List = []
        self.source_type: Optional[str] = None
        # ===== v10.5 新增 =====
        self.keyword: str = ""                # 内容过滤关键词（空=不过滤）
        self.org_exposure: List[dict] = []    # 机构曝光度排行（降序）
        self.top_posts: List[dict] = []       # 热帖榜（热度分降序）
        self.sentiment_dist: Dict[str, int] = {}  # 情感分布（新闻+帖子）
        self.source_agg: List[dict] = []      # 按源聚合
        # ===== v10.6 新增 =====
        self.match_mode: str = "substring"    # 匹配模式：substring/regex/fuzzy

    @property
    def run_count(self) -> int:
        return len(self.runs)

    @property
    def news_count(self) -> int:
        return len(self.news)

    @property
    def post_count(self) -> int:
        return len(self.posts)

    @property
    def text_ad_count(self) -> int:
        return len(self.text_ads)

    @property
    def frame_count(self) -> int:
        return len(self.frames)

    @property
    def video_count(self) -> int:
        return len(self.videos)

    def to_dict(self) -> dict:
        return {
            "since": self.since,
            "until": self.until,
            "keyword": self.keyword,
            "source_type": self.source_type,
            "run_count": self.run_count,
            "news_count": self.news_count,
            "post_count": self.post_count,
            "text_ad_count": self.text_ad_count,
            "frame_count": self.frame_count,
            "video_count": self.video_count,
            "org_exposure_count": len(self.org_exposure),
            "top_post_count": len(self.top_posts),
        }


def query_range(storage: RunStorage, since: Optional[str] = None,
                until: Optional[str] = None,
                source_type: Optional[str] = None,
                source_key: Optional[str] = None,
                keyword: Optional[str] = None,
                match_mode: str = "substring") -> RangeReport:
    """查询时间段数据，返回 RangeReport（v10.6：keyword 过滤 + 深度分析 + 匹配模式）

    keyword 过滤字段：新闻(标题+摘要) / 帖子(标题+正文) / 文字广告(文案) /
    轮播帧(OCR 广告语) / 视频(标题+OCR 摘要)。

    v10.6: match_mode 支持 substring（默认）/ regex / fuzzy。
    """
    report = RangeReport()
    report.since = since
    report.until = until
    report.source_type = source_type
    report.keyword = (keyword or "").strip()
    report.match_mode = match_mode

    report.runs = storage.get_runs_in_range(since, until, source_type)
    report.news = _match_keyword(storage.get_news_in_range(since, until, source_key),
                                 keyword, ["title", "summary"], match_mode)
    report.posts = _match_keyword(storage.get_posts_in_range(since, until, source_key),
                                  keyword, ["title", "content"], match_mode)
    report.text_ads = _match_keyword(storage.get_text_ads_in_range(since, until, source_key),
                                     keyword, ["ad_text"], match_mode)
    report.frames = _match_keyword(storage.get_frames_in_range(since, until, source_key),
                                   keyword, ["ocr_text"], match_mode)
    report.videos = _match_keyword(storage.get_videos_in_range(since, until, source_key),
                                   keyword, ["title", "ocr_combined"], match_mode)
    # v10.5: 一次算齐深度分析（全部离线纯函数，无外部依赖）
    analyze_range(report)
    return report


def analyze_range(report: RangeReport, extra_org_names=None) -> RangeReport:
    """v10.5: 对窗口数据计算深度分析（原地填充 report）。

    - 机构曝光度排行：新闻+帖子 归因到机构（实体词典）
    - 热帖榜：点赞×1 + 回复×5 + 浏览×0.1 综合热度分（ad_fetcher_enhance）
    - 情感分布：词典级情感（text_analysis.lexicon_sentiment）
    - 按源聚合：每个数据源的新闻/帖子/文字广告/帧/视频计数与代表标题
    """
    from entity_attribution import org_exposure_ranking

    # 1. 机构曝光度（新闻标题+摘要、帖子标题+正文 合并归因）
    items = []
    for n in report.news:
        items.append({"text": f"{n.get('title', '') or ''} {n.get('summary', '') or ''}",
                      "sample": n.get("title", "") or ""})
    for p in report.posts:
        items.append({"text": f"{p.get('title', '') or ''} {p.get('content', '') or ''}",
                      "sample": p.get("title", "") or ""})
    report.org_exposure = org_exposure_ranking(
        items, text_fn=lambda x: x["text"], title_fn=lambda x: x["sample"],
        extra_names=extra_org_names)

    # 2. 热帖榜（热度评分复用 v9.1 公式）
    try:
        from ad_fetcher_enhance import compute_hot_score, classify_hot_level
    except Exception:
        compute_hot_score, classify_hot_level = None, None
    if compute_hot_score:
        scored = []
        for p in report.posts:
            try:
                hs = compute_hot_score(
                    like_count=int(p.get("like_count") or 0),
                    reply_count=int(p.get("reply_count") or 0),
                    view_count=int(p.get("view_count") or 0))
            except Exception:
                hs = 0.0
            entry = dict(p)
            entry["hot_score"] = hs
            entry["hot_level"] = classify_hot_level(hs) if classify_hot_level else ""
            scored.append(entry)
        report.top_posts = sorted(scored, key=lambda x: -x["hot_score"])[:10]

    # 3. 情感分布（新闻+帖子）
    try:
        from text_analysis import lexicon_sentiment
        dist: Counter = Counter()
        for n in report.news:
            label, _ = lexicon_sentiment(f"{n.get('title', '') or ''} {n.get('summary', '') or ''}")
            dist[label] += 1
        for p in report.posts:
            label, _ = lexicon_sentiment(f"{p.get('title', '') or ''} {p.get('content', '') or ''}")
            dist[label] += 1
        report.sentiment_dist = dict(dist)
    except Exception:
        report.sentiment_dist = {}

    # 4. 按源聚合（新闻/帖子/文字广告/帧/视频 + 代表标题）
    agg: Dict[str, dict] = {}

    def _slot(key: str, name: str) -> dict:
        return agg.setdefault(key, {"source_key": key, "source_name": name,
                                    "news": 0, "posts": 0, "text_ads": 0,
                                    "frames": 0, "videos": 0, "samples": []})

    for n in report.news:
        s = _slot(n.get("source_key", ""), n.get("source_name", ""))
        s["news"] += 1
        if len(s["samples"]) < 1 and n.get("title"):
            s["samples"].append(n["title"][:30])
    for p in report.posts:
        s = _slot(p.get("source_key", ""), p.get("source_name", ""))
        s["posts"] += 1
        if len(s["samples"]) < 1 and p.get("title"):
            s["samples"].append(p["title"][:30])
    for t in report.text_ads:
        _slot(t.get("source_key", ""), t.get("source_name", ""))["text_ads"] += 1
    for f in report.frames:
        _slot(f.get("app_key", ""), f.get("app_name", f.get("source_name", "")))["frames"] += 1
    for v in report.videos:
        _slot(v.get("source_key", ""), v.get("source_name", ""))["videos"] += 1
    report.source_agg = sorted(
        agg.values(),
        key=lambda x: -(x["news"] + x["posts"] + x["text_ads"] + x["frames"] + x["videos"]))
    return report


def render_range_report(report: RangeReport) -> str:
    """渲染窗口报告为可读文本（终端打印 / Word 概览复用）"""
    lines = []
    lines.append("=" * 60)
    lines.append(f"  时间范围查询报告")
    lines.append(f"  区间：{report.since or '最早'} ~ {report.until or '最新'}"
                 + (f"（数据源类型：{report.source_type}）" if report.source_type else "")
                 + (f"（关键词：{report.keyword}）" if report.keyword else ""))
    lines.append("=" * 60)
    lines.append(f"  采集轮次（runs）：{len(report.runs)} 次")
    lines.append(f"  新闻：{len(report.news)} 篇")
    lines.append(f"  帖子/讨论：{len(report.posts)} 条")
    lines.append(f"  文字广告：{len(report.text_ads)} 条")
    lines.append(f"  轮播广告帧：{len(report.frames)} 帧")
    lines.append(f"  视频广告：{len(report.videos)} 条")

    # runs 时间分布
    if report.runs:
        lines.append("")
        lines.append("采集轮次时间线：")
        for r in report.runs[:20]:
            lines.append(f"  • {r.ts}  {r.apps_spec}  (成功{r.success_count}/失败{r.failure_count})")

    # 新闻 TOP
    if report.news:
        lines.append("")
        lines.append("窗口内新闻（节选）：")
        for n in report.news[:15]:
            lines.append(f"  • [{n.get('source_name', '')}] {n.get('title', '')[:40]}")

    # 帖子 TOP（v10.5：按热度分排序，替代原截断展示）
    if report.top_posts:
        lines.append("")
        lines.append("窗口内热帖榜（热度分=点赞×1+回复×5+浏览×0.1）：")
        for i, p in enumerate(report.top_posts[:10], 1):
            lines.append(f"  {i}. [{p.get('source_name', '')}] {(p.get('title', '') or '')[:40]}"
                         f" (热度{p.get('hot_score', 0):.0f}/{p.get('hot_level', '')})")
    elif report.posts:
        lines.append("")
        lines.append("窗口内帖子（节选）：")
        for p in report.posts[:15]:
            lines.append(f"  • [{p.get('source_name', '')}] {p.get('title', '')[:40]}"
                         f" (回复{p.get('reply_count', 0)})")

    # v10.5: 机构曝光度排行（实体归因）
    if report.org_exposure:
        lines.append("")
        lines.append("机构曝光度排行（窗口内被提及次数）：")
        for i, r in enumerate(report.org_exposure[:10], 1):
            lines.append(f"  {i}. {r['org']}：{r['count']} 条提及")
    elif report.news or report.posts:
        lines.append("")
        lines.append("机构曝光度：窗口内内容未命中任何机构实体")

    # v10.5: 情感分布（新闻+帖子，词典级）
    if report.sentiment_dist:
        cn = {"positive": "正面", "negative": "负面", "neutral": "中性"}
        total = sum(report.sentiment_dist.values()) or 1
        lines.append("")
        lines.append("舆情情感分布（新闻+帖子）：")
        for k, v in sorted(report.sentiment_dist.items(), key=lambda kv: -kv[1]):
            lines.append(f"  • {cn.get(k, k)}：{v} 条（{v / total:.0%}）")

    # v10.5: 按源聚合
    if report.source_agg:
        lines.append("")
        lines.append("按数据源聚合：")
        for s in report.source_agg[:15]:
            parts = []
            if s["news"]: parts.append(f"新闻{s['news']}")
            if s["posts"]: parts.append(f"帖子{s['posts']}")
            if s["text_ads"]: parts.append(f"文字广告{s['text_ads']}")
            if s["frames"]: parts.append(f"轮播帧{s['frames']}")
            if s["videos"]: parts.append(f"视频{s['videos']}")
            lines.append(f"  • {s['source_name'] or s['source_key']}：{' / '.join(parts)}")

    lines.append("")
    lines.append("=" * 60)
    return "\n".join(lines)


# ===== v10.6 结构化导出 =====

def export_range_json(report: RangeReport, path: str) -> str:
    """v10.6: 导出 RangeReport 为 JSON 文件。

    Returns: 写入的文件路径。
    """
    data = {
        "meta": report.to_dict(),
        "news": report.news,
        "posts": report.posts,
        "text_ads": report.text_ads,
        "frames": report.frames,
        "videos": report.videos,
        "org_exposure": report.org_exposure,
        "top_posts": report.top_posts,
        "sentiment_dist": report.sentiment_dist,
        "source_agg": report.source_agg,
    }
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)
    return path


def export_range_csv(report: RangeReport, path: str) -> str:
    """v10.6: 导出 RangeReport 为 CSV 文件（新闻+帖子合并表）。

    字段：type, source_name, title, content, sentiment, score, hot_score, url, time
    Returns: 写入的文件路径。
    """
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    rows = []
    for n in report.news:
        rows.append({
            "type": "news", "source_name": n.get("source_name", ""),
            "title": n.get("title", ""), "content": n.get("summary", ""),
            "url": n.get("url", ""), "time": n.get("publish_time", ""),
        })
    for p in report.posts:
        rows.append({
            "type": "post", "source_name": p.get("source_name", ""),
            "title": p.get("title", ""), "content": p.get("content", ""),
            "url": p.get("url", ""), "time": p.get("publish_time", ""),
            "hot_score": p.get("hot_score", ""),
        })
    for t in report.text_ads:
        rows.append({
            "type": "text_ad", "source_name": t.get("source_name", ""),
            "title": t.get("ad_text", ""), "content": "",
            "url": "", "time": "",
        })

    if not rows:
        with open(path, "w", encoding="utf-8") as f:
            f.write("（无数据）\n")
        return path

    fieldnames = list(rows[0].keys())
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    return path


def export_range_excel(report: RangeReport, path: str) -> str:
    """v10.6: 导出 RangeReport 为 Excel 文件（需 openpyxl）。

    三个 sheet：概览 / 新闻 / 帖子
    Returns: 写入的文件路径。
    """
    try:
        from openpyxl import Workbook
    except ImportError:
        # openpyxl 不可用，降级为 CSV
        csv_path = path.replace(".xlsx", ".csv")
        return export_range_csv(report, csv_path)

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    wb = Workbook()

    # Sheet 1: 概览
    ws = wb.active
    ws.title = "概览"
    meta = report.to_dict()
    for k, v in meta.items():
        ws.append([k, v])
    if report.sentiment_dist:
        ws.append([])
        ws.append(["情感分布", ""])
        for label, count in report.sentiment_dist.items():
            ws.append([label, count])
    if report.org_exposure:
        ws.append([])
        ws.append(["机构曝光度", "提及次数"])
        for r in report.org_exposure[:20]:
            ws.append([r["org"], r["count"]])

    # Sheet 2: 新闻
    ws2 = wb.create_sheet("新闻")
    ws2.append(["来源", "标题", "摘要", "URL", "时间"])
    for n in report.news:
        ws2.append([n.get("source_name", ""), n.get("title", ""),
                     n.get("summary", ""), n.get("url", ""),
                     n.get("publish_time", "")])

    # Sheet 3: 帖子
    ws3 = wb.create_sheet("帖子")
    ws3.append(["来源", "标题", "正文", "回复", "浏览", "热度分", "URL"])
    for p in report.posts:
        ws3.append([p.get("source_name", ""), p.get("title", ""),
                     (p.get("content", "") or "")[:200],
                     p.get("reply_count", 0), p.get("view_count", 0),
                     p.get("hot_score", 0), p.get("url", "")])

    wb.save(path)
    return path
