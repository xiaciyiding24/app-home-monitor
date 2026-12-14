"""alert_engine.py — v10.5 → v10.6 舆情异动预警引擎

纯函数规则集（无外部依赖，可单测），对本期采集结果与上期快照做异动判定：

规则（按严重度）:
    1. negative_sentiment   负面情感占比 ≥ 0.4 且样本 ≥ 5      → high
    2. org_negative         单机构负面提及集中度 ≥ 0.5 且提及 ≥ 3 → medium
    3. hot_post_surge       热帖均值环比 ≥ 2.0                  → medium
    4. ad_volume_surge      广告量环比 ≥ 1.5                    → low
    5. degraded_sources     采集失败源数 > 0（全灭升 high）      → low/high
    6. topic_shift          主题分布环比变化超阈值（v10.6 新增）  → medium
    7. competitor_spike     竞品提及量激增（v10.6 新增）          → medium

v10.6 增强：
    - 可配置阈值（alert_config dict 覆盖默认值）
    - 告警去重（同一 rule+title 连续 N 轮不重复告警）
    - 新增规则 6（主题漂移）和规则 7（竞品异动）

所有规则 fail-open：数据缺失只跳过该规则，不抛异常。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence

_LEVEL_ORDER = {"high": 0, "medium": 1, "low": 2}


# ============================================================
# 数据汇总：ScrapeResult 列表 → 当前快照
# ============================================================
def snapshot_from_results(results: list) -> Dict[str, Any]:
    """从 ScrapeResult 列表提取文本与热度快照（与 storage.get_run_texts 同构）"""
    news_texts: List[str] = []
    post_texts: List[str] = []
    post_hot: List[tuple] = []
    ad_count = 0
    for r in results:
        for n in getattr(r, "news", None) or []:
            text = "{} {}".format(getattr(n, "title", "") or "",
                                  getattr(n, "summary", "") or "").strip()
            if text:
                news_texts.append(text)
        for p in getattr(r, "posts", None) or []:
            text = "{} {}".format(getattr(p, "title", "") or "",
                                  getattr(p, "content", "") or "").strip()
            if text:
                post_texts.append(text)
            post_hot.append((
                getattr(p, "like_count", 0) or 0,
                getattr(p, "reply_count", 0) or 0,
                getattr(p, "view_count", 0) or 0,
            ))
        ad_count += len(getattr(r, "carousel_frames", None) or [])
        ad_count += len(getattr(r, "text_ads", None) or [])
    return {
        "news_texts": news_texts,
        "post_texts": post_texts,
        "post_hot": post_hot,
        "ad_count": ad_count,
    }


# ============================================================
# 规则函数（纯函数）
# ============================================================
def _sentiment_labels(texts: Sequence[str]) -> List[str]:
    if not texts:
        return []
    from text_analysis import lexicon_sentiment
    labels = []
    for t in texts:
        try:
            label, _score = lexicon_sentiment(t)
        except Exception:
            label = "neutral"
        labels.append(label)
    return labels


def _hot_avg(hot: Sequence[tuple]) -> float:
    if not hot:
        return 0.0
    from ad_fetcher_enhance import compute_hot_score
    scores = [compute_hot_score(l or 0, r or 0, v or 0) for (l, r, v) in hot]
    return sum(scores) / len(scores)


def alert_negative_sentiment(texts: Sequence[str],
                             min_samples: int = 5,
                             neg_ratio: float = 0.4) -> Optional[dict]:
    """规则1：整体负面情感占比异动"""
    labels = _sentiment_labels(texts)
    if len(labels) < min_samples:
        return None
    neg = sum(1 for x in labels if x == "negative")
    ratio = neg / len(labels)
    if ratio >= neg_ratio:
        return {
            "rule": "negative_sentiment", "level": "high",
            "title": "负面舆情占比偏高",
            "detail": (f"新闻/帖子样本 {len(labels)} 条，负面 {neg} 条"
                       f"（占比 {ratio:.0%}，阈值 {neg_ratio:.0%}）"),
        }
    return None


def alert_org_negative(texts: Sequence[str],
                       min_mentions: int = 3,
                       neg_ratio: float = 0.5,
                       extra_org_names: Optional[List[str]] = None) -> List[dict]:
    """规则2：机构负面提及集中度（每命中一家机构产出一条告警）"""
    if not texts:
        return []
    from entity_attribution import attribute_orgs
    labels = _sentiment_labels(texts)
    total: Dict[str, int] = {}
    neg: Dict[str, int] = {}
    for text, label in zip(texts, labels):
        try:
            orgs = attribute_orgs(text, extra_names=extra_org_names)
        except Exception:
            orgs = []
        for org in orgs:
            total[org] = total.get(org, 0) + 1
            if label == "negative":
                neg[org] = neg.get(org, 0) + 1
    alerts = []
    for org, n in sorted(total.items(), key=lambda kv: -kv[1]):
        if n < min_mentions:
            continue
        ratio = neg.get(org, 0) / n
        if ratio >= neg_ratio:
            alerts.append({
                "rule": "org_negative", "level": "medium",
                "title": f"「{org}」负面提及集中",
                "detail": f"被提及 {n} 次，其中负面 {neg.get(org, 0)} 次（占比 {ratio:.0%}）",
            })
    return alerts


def alert_hot_post_surge(cur_hot: Sequence[tuple],
                         prev_hot: Optional[Sequence[tuple]],
                         ratio: float = 2.0) -> Optional[dict]:
    """规则3：热帖均值环比激增（无上期数据则跳过）"""
    if not prev_hot or not cur_hot:
        return None
    cur_avg = _hot_avg(cur_hot)
    prev_avg = _hot_avg(prev_hot)
    if prev_avg <= 0:
        return None
    growth = cur_avg / prev_avg
    if growth >= ratio:
        return {
            "rule": "hot_post_surge", "level": "medium",
            "title": "帖子热度环比激增",
            "detail": (f"热帖均值 {prev_avg:.1f} → {cur_avg:.1f}"
                       f"（环比 {growth:.1f} 倍，阈值 {ratio:.1f} 倍）"),
        }
    return None


def alert_ad_volume_surge(cur_count: int, prev_count: Optional[int],
                          ratio: float = 1.5) -> Optional[dict]:
    """规则4：广告量环比激增（无上期数据则跳过）"""
    if not prev_count or prev_count <= 0 or cur_count <= 0:
        return None
    growth = cur_count / prev_count
    if growth >= ratio:
        return {
            "rule": "ad_volume_surge", "level": "low",
            "title": "广告投放量环比上升",
            "detail": (f"广告量 {prev_count} → {cur_count}"
                       f"（环比 {growth:.1f} 倍，阈值 {ratio:.1f} 倍）"),
        }
    return None


def alert_degraded_sources(results: list) -> Optional[dict]:
    """规则5：采集降级源提示（全部失败升级为 high）"""
    total = len(results)
    failed = [r for r in results if not getattr(r, "success", False)]
    if not failed:
        return None
    level = "high" if total > 0 and len(failed) == total else "low"
    names = "、".join(getattr(r, "app_name", "") or getattr(r, "app_key", "")
                      for r in failed[:5])
    suffix = " 等" if len(failed) > 5 else ""
    return {
        "rule": "degraded_sources", "level": level,
        "title": f"采集降级源 {len(failed)}/{total}",
        "detail": f"失败源：{names}{suffix}",
    }


# ===== v10.6 新增规则 =====

def alert_topic_shift(cur_texts: Sequence[str],
                      prev_texts: Optional[Sequence[str]],
                      shift_threshold: float = 0.3,
                      min_samples: int = 5) -> Optional[dict]:
    """规则6：主题分布漂移（v10.6 新增）

    比较本期与上期的主题分布，若最大主题占比变化超过阈值则告警。
    """
    if not cur_texts or not prev_texts:
        return None
    if len(cur_texts) < min_samples or len(prev_texts) < min_samples:
        return None
    try:
        from text_analysis import classify_topic
        from collections import Counter
    except Exception:
        return None

    def _top_ratio(texts):
        dist = Counter(classify_topic(t) for t in texts)
        if not dist:
            return "", 0.0
        top_topic, top_count = dist.most_common(1)[0]
        return top_topic, top_count / len(texts)

    cur_topic, cur_ratio = _top_ratio(cur_texts)
    prev_topic, prev_ratio = _top_ratio(prev_texts)
    if not cur_topic or not prev_topic:
        return None
    shift = abs(cur_ratio - prev_ratio)
    if shift >= shift_threshold:
        return {
            "rule": "topic_shift", "level": "medium",
            "title": "主题分布显著变化",
            "detail": (f"主导主题「{cur_topic}」占比 {cur_ratio:.0%}"
                       f"（上期「{prev_topic}」{prev_ratio:.0%}，"
                       f"变化 {shift:.0%}，阈值 {shift_threshold:.0%}）"),
        }
    return None


def alert_competitor_spike(cur_texts: Sequence[str],
                           prev_texts: Optional[Sequence[str]],
                           spike_ratio: float = 3.0,
                           min_mentions: int = 2) -> List[dict]:
    """规则7：竞品提及量激增（v10.6 新增）

    比较本期与上期各机构的提及次数，若有机构提及量环比 ≥ spike_ratio 则告警。
    """
    if not cur_texts or not prev_texts:
        return []
    try:
        from entity_attribution import attribute_orgs
    except Exception:
        return []

    def _mention_counts(texts):
        counts = {}
        for t in texts:
            try:
                orgs = attribute_orgs(t)
            except Exception:
                orgs = []
            for org in orgs:
                counts[org] = counts.get(org, 0) + 1
        return counts

    cur_counts = _mention_counts(cur_texts)
    prev_counts = _mention_counts(prev_texts)
    alerts = []
    for org, cur_n in sorted(cur_counts.items(), key=lambda kv: -kv[1]):
        if cur_n < min_mentions:
            continue
        prev_n = prev_counts.get(org, 0)
        if prev_n <= 0:
            continue
        ratio = cur_n / prev_n
        if ratio >= spike_ratio:
            alerts.append({
                "rule": "competitor_spike", "level": "medium",
                "title": f"「{org}」提及量激增",
                "detail": (f"提及 {prev_n} → {cur_n} 次"
                           f"（环比 {ratio:.1f} 倍，阈值 {spike_ratio:.1f} 倍）"),
            })
    return alerts


# ===== v10.6 可配置阈值 + 告警去重 =====

_DEFAULT_ALERT_CONFIG = {
    "neg_ratio": 0.4,
    "neg_min_samples": 5,
    "org_neg_ratio": 0.5,
    "org_min_mentions": 3,
    "hot_surge_ratio": 2.0,
    "ad_surge_ratio": 1.5,
    "topic_shift_threshold": 0.3,
    "competitor_spike_ratio": 3.0,
    "dedup_window": 3,  # 告警去重窗口（轮次）
}


def _deduplicate(alerts: List[dict],
                 prev_alert_keys: Optional[List[str]] = None) -> List[dict]:
    """v10.6: 告警去重——与近期告警比对，跳过已告警过的 rule+title 组合。"""
    if not prev_alert_keys:
        return alerts
    prev_set = set(prev_alert_keys)
    return [a for a in alerts
            if f"{a.get('rule', '')}:{a.get('title', '')}" not in prev_set]


# ============================================================
# 报告组装
# ============================================================
def build_alert_report(results: list,
                       prev_snapshot: Optional[Dict[str, Any]] = None,
                       extra_org_names: Optional[List[str]] = None,
                       alert_config: Optional[Dict[str, Any]] = None,
                       prev_alert_keys: Optional[List[str]] = None,
                       ) -> Dict[str, Any]:
    """汇总全部规则，产出告警报告。

    v10.6: 支持可配置阈值 + 新增规则6/7 + 告警去重。

    Args:
        results: 本期 ScrapeResult 列表
        prev_snapshot: 上期快照（storage.get_run_texts 结构），None 则跳过环比规则
        extra_org_names: 并入机构归因的监控源名（一般传监控 APP 名）
        alert_config: 可配置阈值覆盖（覆盖 _DEFAULT_ALERT_CONFIG 中的值）
        prev_alert_keys: 近期告警 key 列表（用于去重），格式 ["rule:title", ...]
    """
    cfg = dict(_DEFAULT_ALERT_CONFIG)
    if alert_config:
        cfg.update(alert_config)

    cur = snapshot_from_results(results)
    all_texts = cur["news_texts"] + cur["post_texts"]
    alerts: List[dict] = []

    try:
        a = alert_negative_sentiment(
            all_texts, min_samples=cfg["neg_min_samples"],
            neg_ratio=cfg["neg_ratio"])
        if a:
            alerts.append(a)
    except Exception:
        pass
    try:
        alerts.extend(alert_org_negative(
            all_texts, min_mentions=cfg["org_min_mentions"],
            neg_ratio=cfg["org_neg_ratio"], extra_org_names=extra_org_names))
    except Exception:
        pass
    try:
        a = alert_hot_post_surge(
            cur["post_hot"], (prev_snapshot or {}).get("post_hot"),
            ratio=cfg["hot_surge_ratio"])
        if a:
            alerts.append(a)
    except Exception:
        pass
    try:
        a = alert_ad_volume_surge(
            cur["ad_count"], (prev_snapshot or {}).get("ad_count"),
            ratio=cfg["ad_surge_ratio"])
        if a:
            alerts.append(a)
    except Exception:
        pass
    try:
        a = alert_degraded_sources(results)
        if a:
            alerts.append(a)
    except Exception:
        pass
    # v10.6 新增规则6：主题分布漂移
    try:
        prev_texts = ((prev_snapshot or {}).get("news_texts", []) +
                      (prev_snapshot or {}).get("post_texts", []))
        a = alert_topic_shift(all_texts, prev_texts,
                              shift_threshold=cfg["topic_shift_threshold"])
        if a:
            alerts.append(a)
    except Exception:
        pass
    # v10.6 新增规则7：竞品提及量激增
    try:
        prev_texts = ((prev_snapshot or {}).get("news_texts", []) +
                      (prev_snapshot or {}).get("post_texts", []))
        alerts.extend(alert_competitor_spike(
            all_texts, prev_texts,
            spike_ratio=cfg["competitor_spike_ratio"]))
    except Exception:
        pass

    # v10.6 告警去重
    alerts = _deduplicate(alerts, prev_alert_keys)

    alerts.sort(key=lambda x: _LEVEL_ORDER.get(x.get("level", "low"), 3))
    counts = {"high": 0, "medium": 0, "low": 0}
    for a in alerts:
        counts[a["level"]] = counts.get(a["level"], 0) + 1
    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "alerts": alerts,
        "counts": counts,
        "has_prev": bool(prev_snapshot),
        "alert_keys": [f"{a['rule']}:{a['title']}" for a in alerts],
        "stats": {
            "news_count": len(cur["news_texts"]),
            "post_count": len(cur["post_texts"]),
            "ad_count": cur["ad_count"],
            "prev_ad_count": (prev_snapshot or {}).get("ad_count", 0),
            "hot_avg": round(_hot_avg(cur["post_hot"]), 1),
        },
    }


def prev_snapshot_from_storage(storage, exclude_run_id: Optional[int] = None
                               ) -> Optional[Dict[str, Any]]:
    """从 storage 取最近一次（排除当前 run）的文本快照；无可用数据返回 None"""
    try:
        runs = storage.list_runs(limit=5)
        for run in runs:
            if exclude_run_id is not None and getattr(run, "id", None) == exclude_run_id:
                continue
            return storage.get_run_texts(run.id)
    except Exception:
        pass
    return None


_LEVEL_ICON = {"high": "🔴", "medium": "🟠", "low": "🟡"}


def render_alert_summary(report: Dict[str, Any]) -> str:
    """终端摘要文本（无告警时给一行安心提示）"""
    if not report:
        return "（未生成预警报告）"
    alerts = report.get("alerts") or []
    counts = report.get("counts") or {}
    lines = ["—— 舆情异动预警（v10.5）——"]
    if not alerts:
        prev_note = "" if report.get("has_prev") else "（无上期数据，环比规则未启用）"
        lines.append(f"✅ 未触发预警规则{prev_note}")
    else:
        lines.append(
            f"共 {len(alerts)} 条：高 {counts.get('high', 0)} / "
            f"中 {counts.get('medium', 0)} / 低 {counts.get('low', 0)}")
        for a in alerts:
            lines.append(f"  {_LEVEL_ICON.get(a['level'], '·')} [{a['level']}] "
                         f"{a['title']}：{a['detail']}")
    return "\n".join(lines)
