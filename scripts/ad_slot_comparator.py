# -*- coding: utf-8 -*-
"""
ad_slot_comparator.py - v11 横向广告位数据对比分析（纯函数，零浏览器依赖）

消费 ``ScrapeResult.slots``（由 ad_slot_extractor 归一化产出），在机构 × 广告位
两个维度上做多维度对比、差异识别与可比性校验，输出 JSON 可序列化报告供
Word 板块 14 / MCP / 终端复用。

对比维度：
  1. 覆盖度：多少机构设有该类广告位、位次数量
  2. 投放量：各机构在同一广告位的素材条数（item_count）
  3. 强度：ad_score（话术关键词命中数）均值/峰值
  4. 意图：拉新/促活/留存/挽回分布与主导意图
  5. 主题：推广主题 top-N（复用 commentary_engine 词典）
  6. 差异：领先/落后、缺失位、意图分歧、主题分歧、素材复用

差异识别均为可解释的中文要点，不输出"看起来不同"这类无依据结论。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from typing import Dict, Iterable, List, Optional, Tuple

from ad_slot_extractor import (SLOT_TYPE_CN, SLOT_TYPE_ORDER,
                               SLOT_TYPE_OTHER, completeness_summary,
                               normalize_position)

# ============================================================================
# 词典（与 commentary_engine 同源；导入失败时降级空表，不阻断分析）
# ============================================================================
try:
    from commentary_engine import HOTSALES_KEYWORDS, _classify_text_by_keywords
except Exception:  # pragma: no cover - 仅在依赖缺失时触发
    HOTSALES_KEYWORDS = {}
    def _classify_text_by_keywords(text: str, keywords=None) -> List[str]:
        return []

INTENTS = ("拉新", "促活", "留存", "挽回", "其他")


def _safe_text(values: Iterable[str]) -> str:
    return " ".join(v for v in values if v)[:1000]


def _themes(slot) -> List[str]:
    text = _safe_text(getattr(slot, "ad_text_samples", None) or [])
    if not text:
        return []
    found: List[str] = []
    # commentary_engine._classify_text_by_keywords 返回单个主导主题（Optional[str]）；
    # 这里逐条样本归类，保留每个广告位上的主题分布。
    for sample in (getattr(slot, "ad_text_samples", None) or [])[:8]:
        try:
            theme = _classify_text_by_keywords(str(sample))
        except TypeError:
            theme = _classify_text_by_keywords(str(sample), HOTSALES_KEYWORDS)
        except Exception:
            theme = None
        if theme and str(theme) not in found:
            found.append(str(theme))
        if len(found) >= 3:
            break
    return found


def _slots_of(result) -> List:
    slots = getattr(result, "slots", None) or []
    if slots:
        return list(slots)
    # 兼容未经过 extractor 的结果（测试/直接调用）
    try:
        from ad_slot_extractor import build_ad_slots
        return build_ad_slots(result)
    except Exception:
        return []


def _institution(result) -> Tuple[str, str, str]:
    key = getattr(result, "app_key", "") or getattr(result, "app_name", "") or "unknown"
    name = getattr(result, "app_name", "") or key
    category = getattr(result, "category", "") or ""
    return key, name, category


# ============================================================================
# 核心：机构 × 广告位矩阵
# ============================================================================

def build_slot_matrix(results: Iterable) -> Dict[str, list]:
    """构建两个视角的对比矩阵（JSON 可序列化）。

    by_slot: 同一广告位下各机构的投放详情（含 item_count/ad_score/intent/themes）
    by_institution: 每个机构占位的位类型、总量、平均分、主导意图
    """
    by_slot: Dict[str, dict] = {}
    by_inst: Dict[str, dict] = {}
    # 同一机构同一归一化位可能跨多个 page_index；矩阵里只算一个机构，素材累加。
    slot_entries: Dict[str, Dict[str, dict]] = defaultdict(dict)

    for result in results or []:
        key, name, category = _institution(result)
        inst = by_inst.setdefault(key, {
            "source_key": key, "source_name": name, "category": category,
            "source_type": getattr(result, "source_type", "app") or "app",
            "slot_count": 0, "total_items": 0, "slot_types": [],
            "top_slot": "", "top_slot_items": 0,
            "ad_score_sum": 0, "ad_score_max": 0, "scored_slots": 0,
            "intent_counts": Counter(), "theme_counts": Counter(),
        })
        for slot in _slots_of(result):
            # 位键用归一化后的类型+位置（page_index 仅同一机构内区分，跨机构忽略）
            slot_key = f"{slot.slot_type}|{normalize_position(slot.raw_position, slot.slot_type)}"
            row = by_slot.setdefault(slot_key, {
                "slot_key": slot_key,
                "slot_type": slot.slot_type,
                "slot_label": SLOT_TYPE_CN.get(slot.slot_type, SLOT_TYPE_CN[SLOT_TYPE_OTHER]),
                "normalized_position": normalize_position(slot.raw_position, slot.slot_type),
                "institution_count": 0,
                "total_items": 0,
                "ad_score_sum": 0,
                "scored_institutions": 0,
                "intent_counts": Counter(),
                "theme_counts": Counter(),
                "institutions": [],
            })

            themes = _themes(slot)
            intent = getattr(slot, "ad_intent", "") or "其他"
            score = int(getattr(slot, "ad_score", 0) or 0)
            items = int(getattr(slot, "item_count", 0) or 0)

            entry = slot_entries[slot_key].get(key)
            if entry is None:
                entry = {
                    "source_key": key, "source_name": name, "category": category,
                    "items": items, "ad_score": score, "intent": intent,
                    "themes": list(themes),
                    "samples": (getattr(slot, "ad_text_samples", None) or [])[:2],
                }
                slot_entries[slot_key][key] = entry
                row["institutions"].append(entry)
            else:
                entry["items"] += items
                entry["ad_score"] = max(entry["ad_score"], score)
                if intent and intent != "其他" and entry["intent"] in ("", "其他"):
                    entry["intent"] = intent
                for theme in themes:
                    if theme not in entry["themes"]:
                        entry["themes"].append(theme)
                entry["samples"] = (entry["samples"] + (getattr(slot, "ad_text_samples", None) or [])[:2])[:2]

            inst["slot_count"] += 1
            inst["total_items"] += items
            inst["ad_score_sum"] += score
            inst["ad_score_max"] = max(inst["ad_score_max"], score)
            if score:
                inst["scored_slots"] += 1
            inst["intent_counts"][intent] += 1
            inst["theme_counts"].update(themes)
            if items > inst["top_slot_items"]:
                inst["top_slot_items"] = items
                inst["top_slot"] = slot_key
            if slot.slot_type not in inst["slot_types"]:
                inst["slot_types"].append(slot.slot_type)

    # 从去重后的机构条目重算位级汇总，保证 institution_count 不因多页重复计数
    for row in by_slot.values():
        insts = row["institutions"]
        row["institution_count"] = len(insts)
        row["total_items"] = sum(i["items"] for i in insts)
        row["ad_score_sum"] = sum(i["ad_score"] for i in insts)
        row["scored_institutions"] = sum(1 for i in insts if i["ad_score"])
        row["intent_counts"] = Counter(i["intent"] for i in insts if i["intent"])
        row["theme_counts"] = Counter(t for i in insts for t in (i["themes"] or []))
        insts.sort(key=lambda x: (-x["items"], -x["ad_score"], x["source_name"]))
        row["avg_ad_score"] = round(row["ad_score_sum"] / len(insts), 2) if insts else 0
        row["intent_dist"] = dict(row["intent_counts"].most_common())
        row["theme_top"] = [t for t, _ in row["theme_counts"].most_common(3)]
        row["intent_counts"] = dict(row["intent_counts"])
        row["theme_counts"] = dict(row["theme_counts"])
    for inst in by_inst.values():
        inst["avg_ad_score"] = round(inst["ad_score_sum"] / inst["scored_slots"], 2) if inst["scored_slots"] else 0
        inst["intent_dist"] = dict(inst["intent_counts"].most_common())
        inst["theme_top"] = [t for t, _ in inst["theme_counts"].most_common(3)]
        inst["slot_type_count"] = len(inst["slot_types"])
        inst["intent_counts"] = dict(inst["intent_counts"])
        inst["theme_counts"] = dict(inst["theme_counts"])

    slot_rows = sorted(by_slot.values(), key=lambda r: (-r["institution_count"],
                                                        -r["total_items"], r["slot_key"]))
    inst_rows = sorted(by_inst.values(), key=lambda r: (-r["slot_count"],
                                                        -r["total_items"], r["source_name"]))
    return {"by_slot": slot_rows, "by_institution": inst_rows}


# ============================================================================
# 差异识别
# ============================================================================

def identify_differences(matrix: Dict[str, list], min_institutions: int = 2) -> List[dict]:
    """识别机构间广告位差异（可解释、有依据）。"""
    diffs: List[dict] = []
    inst_total = len(matrix.get("by_institution", []))

    for row in matrix.get("by_slot", []):
        insts = row.get("institutions", [])
        if len(insts) < min_institutions or inst_total < min_institutions:
            # 单机构独占位：Monarch 差异（可比性有限但业务上有意义）
            if insts:
                missing = max(0, inst_total - 1)
                diffs.append({
                    "kind": "slot_monopoly", "slot": row["slot_label"],
                    "position": row["normalized_position"],
                    "metric": "覆盖度",
                    "leader": insts[0]["source_name"], "laggard": "（其余机构）",
                    "gap": missing,
                    "note": f"该位仅 {insts[0]['source_name']} 设有；{missing} 家机构缺失",
                })
            continue

        # 投放量差异（首位 vs 末位）
        top, bottom = insts[0], insts[-1]
        gap = top["items"] - bottom["items"]
        if top["items"] and gap >= 2:
            diffs.append({
                "kind": "volume_gap", "slot": row["slot_label"],
                "position": row["normalized_position"],
                "metric": "投放量", "leader": top["source_name"],
                "laggard": bottom["source_name"], "gap": gap,
                "note": (f"{top['source_name']} {top['items']} 条 vs {bottom['source_name']} "
                         f"{bottom['items']} 条（差 {gap}）"),
            })

        # 强度差异
        scored = [i for i in insts if i["ad_score"]]
        if len(scored) >= 2:
            hi = max(scored, key=lambda i: i["ad_score"])
            lo = min(scored, key=lambda i: i["ad_score"])
            if hi["ad_score"] - lo["ad_score"] >= 3:
                diffs.append({
                    "kind": "intensity_gap", "slot": row["slot_label"],
                    "position": row["normalized_position"],
                    "metric": "文案强度",
                    "leader": hi["source_name"], "laggard": lo["source_name"],
                    "gap": hi["ad_score"] - lo["ad_score"],
                    "note": (f"广告话术强度 {hi['ad_score']} vs {lo['ad_score']}"
                             f"（差 {hi['ad_score'] - lo['ad_score']}）"),
                })

        # 意图分歧：主导意图不止一种
        intents = {i["intent"] for i in insts if i["intent"] and i["intent"] != "其他"}
        if len(intents) >= 2:
            diffs.append({
                "kind": "intent_divergence", "slot": row["slot_label"],
                "position": row["normalized_position"],
                "metric": "投放意图",
                "leader": top["source_name"], "laggard": bottom["source_name"],
                "gap": len(intents),
                "note": "同一广告位出现多种主导意图：" + " / ".join(sorted(intents)),
            })

        # 主题分歧：各机构 Top 主题集合不同
        themes = {t for i in insts for t in (i.get("themes") or []) if t}
        if len(themes) >= 3:
            diffs.append({
                "kind": "theme_divergence", "slot": row["slot_label"],
                "position": row["normalized_position"],
                "metric": "推广主题",
                "leader": top["source_name"], "laggard": bottom["source_name"],
                "gap": len(themes),
                "note": "该位覆盖主题较分散：" + " / ".join(sorted(themes)[:6]),
            })

    # 广告位覆盖差异：某位类型只在少数机构出现
    for slot_type in SLOT_TYPE_ORDER:
        rows = [r for r in matrix.get("by_slot", []) if r["slot_type"] == slot_type]
        if not rows or inst_total < 2:
            continue
        covered = len({i["source_key"] for r in rows for i in r["institutions"]})
        ratio = covered / inst_total
        if 0 < ratio < 0.5 and covered >= 1:
            diffs.append({
                "kind": "slot_coverage_gap", "slot": SLOT_TYPE_CN.get(slot_type, slot_type),
                "position": "（全部位置）", "metric": "覆盖率",
                "leader": "已覆盖机构", "laggard": "未覆盖机构",
                "gap": inst_total - covered,
                "note": (f"{SLOT_TYPE_CN.get(slot_type, slot_type)}仅 {covered}/{inst_total} "
                         f"家机构设有（{ratio:.0%}）"),
            })

    return diffs


def comparability_notes(matrix: Dict[str, list], results: Iterable) -> List[str]:
    """可比性提示：告诉用户哪些对比是可靠的、哪些受数据缺失影响。"""
    notes: List[str] = []
    insts = matrix.get("by_institution", [])
    if len(insts) < 2:
        notes.append("机构数不足 2 家，横向对比仅供参考")
    slot_rows = matrix.get("by_slot", [])
    if not slot_rows:
        notes.append("本次未提取到广告位，无法做横向对比")
    multi = [r for r in slot_rows if r["institution_count"] >= 2]
    if slot_rows and len(multi) / len(slot_rows) < 0.3:
        notes.append("多数广告位仅单一机构出现，位次可比性有限")
    try:
        summary = completeness_summary(results)
        ratio = summary.get("coverage_ratio", 0)
        if ratio < 0.8:
            notes.append(f"仅 {ratio:.0%} 的机构提取到广告位，缺失机构不参与对比")
        if summary.get("slots_without_score"):
            notes.append(f"{summary['slots_without_score']} 个广告位无强度分（未识别到话术关键词）")
    except Exception:
        pass
    if not notes:
        notes.append("广告位归一化成功，覆盖多机构多类型，对比结果可直接横向解读")
    return notes


def full_ad_slot_report(results: Iterable, min_institutions: int = 2) -> Dict:
    """一站式报告：矩阵 + 差异 + 可比性 + 人话要点。"""
    results = list(results or [])
    matrix = build_slot_matrix(results)
    diffs = identify_differences(matrix, min_institutions=min_institutions)
    notes = comparability_notes(matrix, results)
    try:
        completeness = completeness_summary(results)
    except Exception:
        completeness = {}

    highlights: List[str] = []
    insts = matrix.get("by_institution", [])
    if insts:
        leader = insts[0]
        highlights.append(
            f"广告位覆盖最广：{leader['source_name']}（{leader['slot_count']} 个位 / "
            f"{leader['total_items']} 条素材）")
    slot_rows = matrix.get("by_slot", [])
    if slot_rows:
        hot = slot_rows[0]
        highlights.append(
            f"最活跃广告位：{hot['slot_label']}·{hot['normalized_position']}"
            f"（{hot['institution_count']} 家机构 / {hot['total_items']} 条）")
    if diffs:
        kinds = Counter(d["kind"] for d in diffs)
        top_kind = kinds.most_common(1)[0]
        highlights.append(f"最显著差异类型：{top_kind[0]}（{top_kind[1]} 处）")
    highlights.extend(notes[:2])

    return {
        "by_slot": matrix["by_slot"],
        "by_institution": matrix["by_institution"],
        "differences": diffs,
        "comparability": notes,
        "completeness": completeness,
        "highlights": highlights,
        "institution_count": len(insts),
        "slot_count": len(slot_rows),
    }


if __name__ == "__main__":
    print("ad_slot_comparator 模块自测")
    print("  full_ad_slot_report([]) ->",
          {k: v for k, v in full_ad_slot_report([]).items()
           if k in ("institution_count", "slot_count", "highlights")})
