# -*- coding: utf-8 -*-
"""
entity_attribution.py - 机构实体归因（v10.5 新增）

把新闻标题/正文/帖子文本归因到具体金融机构（基金公司/银行/券商/保险/
第三方销售/互联网金融），支撑：
  - --query 模式的机构曝光度排行
  - 舆情预警（某机构负面集中）
  - 跨源对比的机构维度细化

设计要点：
  - ORG_ALIASES 内置金融全类别主流机构别名（canonical → 别名列表）
  - 最长别名优先匹配 + 区间掩码，防"招商银行/招商证券"类前缀碰撞
  - build_alias_index(extra_names) 支持把监控注册表的源名并入归因目标
  - 纯离线词典，无外部依赖，可单测
"""

from __future__ import annotations
import re
from typing import Dict, List, Optional, Callable, Iterable

# ============================================================
# 机构别名词典（canonical → 别名）
# 别名必须无歧义：单字/双字泛词（如"招商"）不入典，防误归因
# ============================================================
ORG_ALIASES: Dict[str, List[str]] = {
    # ===== 基金公司 =====
    "易方达基金": ["易方达"],
    "华夏基金": [],
    "南方基金": [],
    "嘉实基金": ["嘉实"],
    "广发基金": [],
    "富国基金": [],
    "博时基金": [],
    "国泰基金": [],
    "汇添富基金": ["汇添富"],
    "中欧基金": [],
    "招商基金": [],
    "工银瑞信": ["工银瑞信基金"],
    "建信基金": [],
    "交银施罗德": ["交银基金", "交银施罗德基金"],
    "兴证全球基金": ["兴全基金", "兴证全球"],
    "景顺长城": ["景顺长城基金"],
    "华安基金": [],
    "鹏华基金": [],
    "大成基金": [],
    "银华基金": [],
    "天弘基金": [],
    "永赢基金": [],
    "泉果基金": [],
    "睿远基金": [],
    "中庚基金": [],
    # ===== 银行 =====
    "工商银行": ["工行"],
    "农业银行": ["农行"],
    "中国银行": ["中行"],
    "建设银行": ["建行"],
    "交通银行": ["交行"],
    "邮储银行": ["邮政储蓄银行", "邮储"],
    "招商银行": ["招行"],
    "中信银行": [],
    "浦发银行": ["浦东发展银行"],
    "兴业银行": [],
    "民生银行": ["中国民生银行"],
    "光大银行": ["中国光大银行"],
    "平安银行": [],
    "华夏银行": [],
    "北京银行": [],
    "上海银行": [],
    "宁波银行": [],
    "江苏银行": [],
    "南京银行": [],
    "微众银行": [],
    "网商银行": [],
    # ===== 券商 =====
    "中信证券": [],
    "国泰君安": ["国君证券"],
    "华泰证券": ["华泰"],
    "广发证券": [],
    "海通证券": [],
    "招商证券": [],
    "国信证券": [],
    "中金公司": ["中金财富", "中国国际金融"],
    "东方财富证券": ["东方财富"],
    "银河证券": ["中国银河证券"],
    "申万宏源": [],
    "兴业证券": [],
    "东方证券": [],
    "光大证券": [],
    "方正证券": [],
    "平安证券": [],
    # ===== 保险 =====
    "平安人寿": ["平安保险", "中国平安"],
    "中国人寿": ["国寿"],
    "太平洋保险": ["太保"],
    "新华保险": [],
    "泰康人寿": ["泰康养老", "泰康"],
    "中国人保": ["人保"],
    "众安保险": [],
    # ===== 第三方销售 / 互联网理财 =====
    "天天基金": ["天天基金网"],
    "蚂蚁财富": ["蚂蚁基金", "支付宝理财"],
    "蛋卷基金": [],
    "京东金融": [],
    "盈米基金": ["盈米且慢", "且慢"],
    "好买基金": [],
    "陆基金": ["陆家嘴基金"],
    "度小满": ["百度理财"],
    "腾讯理财通": ["理财通"],
    "同花顺": ["同花顺爱基金"],
    "雪球": ["蛋卷"],
    "诺亚财富": ["诺亚"],
    "恒天财富": [],
}


def build_alias_index(extra_names: Optional[Iterable[str]] = None) -> Dict[str, str]:
    """构建 别名 → 机构标准名 索引。

    Args:
        extra_names: 额外并入的名称（如监控注册表 151 家源名），
                     映射到自身；与内置别名冲突时内置优先。

    Returns:
        {alias: canonical}
    """
    index: Dict[str, str] = {}
    for canonical, aliases in ORG_ALIASES.items():
        index[canonical] = canonical
        for a in aliases:
            if a:
                index[a] = canonical
    for name in extra_names or []:
        name = (name or "").strip()
        if name and name not in index:
            index[name] = name
    return index


def _find_spans(text: str, alias: str) -> List[tuple]:
    """返回 alias 在 text 中的所有 (start, end) 区间"""
    spans = []
    start = 0
    while True:
        i = text.find(alias, start)
        if i < 0:
            break
        spans.append((i, i + len(alias)))
        start = i + len(alias)
    return spans


def attribute_orgs(text: str, extra_names: Optional[Iterable[str]] = None,
                   index: Optional[Dict[str, str]] = None) -> List[str]:
    """把文本归因到机构列表（按首次出现顺序，去重）。

    最长别名优先 + 区间掩码：长别名命中后其区间不再参与短别名匹配，
    避免"招商银行"同时命中"招商证券"式碰撞（词典本身已避免同前缀，
    此层为双保险，也防 extra_names 引入碰撞）。

    Args:
        text: 待归因文本（标题+正文拼接）
        extra_names: 额外机构名（并入索引）
        index: 预构建索引（批量调用时避免重复构建）

    Returns:
        机构标准名列表（首次出现顺序，去重）；空文本/无命中返回 []
    """
    t = (text or "").strip()
    if not t:
        return []
    if index is None:
        index = build_alias_index(extra_names)
    # 最长优先
    aliases = sorted(index.keys(), key=len, reverse=True)
    taken: List[tuple] = []  # 已占用区间
    hits: Dict[str, int] = {}  # canonical → 首次出现位置
    for alias in aliases:
        for (s, e) in _find_spans(t, alias):
            if any(not (e <= ts or s >= te) for (ts, te) in taken):
                continue  # 与已占区间重叠 → 跳过
            taken.append((s, e))
            canonical = index[alias]
            if canonical not in hits:
                hits[canonical] = s
    return [c for c, _ in sorted(hits.items(), key=lambda kv: kv[1])]


def attribute_counts(text: str, extra_names: Optional[Iterable[str]] = None,
                     index: Optional[Dict[str, str]] = None) -> Dict[str, int]:
    """统计文本中各机构出现次数（同区间掩码规则）。"""
    t = (text or "").strip()
    if not t:
        return {}
    if index is None:
        index = build_alias_index(extra_names)
    aliases = sorted(index.keys(), key=len, reverse=True)
    taken: List[tuple] = []
    counts: Dict[str, int] = {}
    for alias in aliases:
        for (s, e) in _find_spans(t, alias):
            if any(not (e <= ts or s >= te) for (ts, te) in taken):
                continue
            taken.append((s, e))
            canonical = index[alias]
            counts[canonical] = counts.get(canonical, 0) + 1
    return counts


def org_exposure_ranking(items: List, text_fn: Callable,
                         extra_names: Optional[Iterable[str]] = None,
                         title_fn: Optional[Callable] = None,
                         max_samples: int = 2) -> List[dict]:
    """机构曝光度排行：统计每个机构被多少条内容提及。

    Args:
        items: 内容列表（新闻/帖子）
        text_fn: item → 归因文本（如 标题+摘要）
        extra_names: 额外机构名
        title_fn: item → 样例句（缺省用 text_fn 截断）
        max_samples: 每机构保留样例句数

    Returns:
        [{"org", "count", "samples"}]，按 count 降序
    """
    index = build_alias_index(extra_names)
    agg: Dict[str, dict] = {}
    for it in items:
        try:
            text = text_fn(it)
        except Exception:
            continue
        for org in attribute_orgs(text, index=index):
            entry = agg.setdefault(org, {"org": org, "count": 0, "samples": []})
            entry["count"] += 1
            if len(entry["samples"]) < max_samples:
                sample = (title_fn(it) if title_fn else (text or "")) or ""
                sample = sample.strip()[:40]
                if sample:
                    entry["samples"].append(sample)
    return sorted(agg.values(), key=lambda x: (-x["count"], x["org"]))


def render_exposure_text(ranking: List[dict], top_n: int = 10) -> str:
    """渲染机构曝光度排行为可读文本"""
    if not ranking:
        return "（窗口内内容未命中任何机构实体）"
    lines = []
    for i, r in enumerate(ranking[:top_n], 1):
        lines.append(f"  {i}. {r['org']}：{r['count']} 条提及")
        for s in r.get("samples", []):
            lines.append(f"       · {s}")
    return "\n".join(lines)
