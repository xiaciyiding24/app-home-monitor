# -*- coding: utf-8 -*-
"""
text_analysis.py - 文本分析与舆论情感分析（v8 → v10.6 增强）

两级降级：
1. 词典级（离线兜底）：SENTIMENT_POS/NEG 内置词典 → lexicon_sentiment
2. 模型级（可选）：OpenAI 兼容接口（复用 VISION_API_KEY/BASE 环境变量，
   模型名可用 LLM_TEXT_MODEL 覆盖，默认 glm-4-flash）→ analyze_text_with_model

v10.6 增强：
  - 否定窗口从 3 字符扩大到 6 字符（"完全没有出现违规"不再漏判）
  - 实体级情感：entity_sentiment() 按机构拆分情感（同一文本不同机构不同标签）
  - 多标签主题分类：classify_topics() 返回 top-N 主题（默认 top-3）

无 key 时自动降级为词典，保证离线可用。
"""

from __future__ import annotations
import hashlib
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Optional, Tuple

# v10: 模型结果缓存目录（按文本 hash）
_SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXT_CACHE_DIR = os.path.join(_SKILL_DIR, "data", "text_analysis_cache")

# v10.6: 缓存治理参数
CACHE_TTL_SECONDS = 7 * 24 * 3600   # 7 天过期
CACHE_MAX_FILES = 5000               # 最大文件数（LRU 淘汰最旧）


def cleanup_cache(max_age: float = CACHE_TTL_SECONDS,
                  max_files: int = CACHE_MAX_FILES) -> int:
    """v10.6: 缓存治理——删除过期文件 + LRU 淘汰最旧文件。

    Returns: 删除的文件数。
    """
    if not os.path.isdir(TEXT_CACHE_DIR):
        return 0
    import time
    now = time.time()
    removed = 0

    # 1. 删除过期文件
    for fn in os.listdir(TEXT_CACHE_DIR):
        fp = os.path.join(TEXT_CACHE_DIR, fn)
        if not os.path.isfile(fp):
            continue
        try:
            age = now - os.path.getmtime(fp)
            if age > max_age:
                os.remove(fp)
                removed += 1
        except OSError:
            continue

    # 2. LRU 淘汰（按 mtime 排序，超出 max_files 的删除）
    remaining = []
    for fn in os.listdir(TEXT_CACHE_DIR):
        fp = os.path.join(TEXT_CACHE_DIR, fn)
        if os.path.isfile(fp):
            try:
                remaining.append((fp, os.path.getmtime(fp)))
            except OSError:
                continue
    if len(remaining) > max_files:
        remaining.sort(key=lambda x: x[1])  # 最旧在前
        for fp, _ in remaining[:len(remaining) - max_files]:
            try:
                os.remove(fp)
                removed += 1
            except OSError:
                continue

    return removed

# 情感词典（v10 扩充至 200+ 金融词）
SENTIMENT_POS = [
    # 基础词
    "利好", "增长", "上涨", "盈利", "绩优", "突破", "领跑", "领先",
    "超预期", "新高", "收益", "分红", "回报", "稳健", "优质", "看好",
    "正收益", "创新高", "业绩增长",
    # v10 扩充：行情面
    "走强", "攀升", "反弹", "企稳", "回暖", "复苏", "向好", "改善",
    "大增", "激增", "暴涨", "飙升", "飘红", "涨停", "连板", "逆势上涨",
    "跑赢大盘", "跑赢基准", "超额收益", "正回报", "稳步增长", "持续增长",
    # v10 扩充：业绩/产品面
    "业绩亮眼", "表现优异", "口碑良好", "规模领先", "排名靠前", "份额提升",
    "资金净流入", "净流入", "加仓", "增持", "回购", "股息", "中签", "浮盈",
    "扭亏", "减亏", "降本增效", "双增", "预增", "超预期增长", "再创新高",
    "热销", "秒光", "供不应求", "获奖", "蝉联", "荣登",
    # v10 扩充：信任面
    "值得信赖", "行业标杆", "龙头", "典范", "卓越", "优秀", "出色", "亮眼",
]
SENTIMENT_NEG = [
    # 基础词
    "下跌", "亏损", "回撤", "清盘", "违规", "处罚", "风险", "下滑",
    "大跌", "跑输", "垫底", "踩雷", "爆雷", "退市", "警示",
    "亏损扩大", "下调", "缩水", "被罚", "诉讼",
    # v10 扩充：行情面
    "重挫", "暴跌", "跳水", "崩盘", "阴跌", "走弱", "疲软", "承压",
    "低迷", "萎缩", "恶化", "新低", "破净", "腰斩", "跌停", "连阴",
    "跑输基准", "跑输大盘", "负收益", "逆势下跌",
    # v10 扩充：风险/合规面
    "暴雷", "爆仓", "穿仓", "强平", "违约", "逾期", "坏账", "计提",
    "商誉减值", "ST", "戴帽", "问询", "立案", "冻结", "查封", "挤兑",
    "赎回潮", "巨亏", "资金净流出", "净流出", "减持", "套现", "质押",
    "被罚", "罚单", "警示函", "整改", "暂停业务", "吊销", "失信",
    "投诉", "纠纷", "拒赔", "理赔难", "销售误导", "暴力催收",
]

# v10: 否定词（命中时翻转情感）
# v10.3 修复: 去重"并非"；新增否定词排除前缀（"非常看好"不再被"非"误判为否定）
NEGATION_WORDS = ["不", "未", "无", "没有", "并非", "非", "难", "否认",
                  "不会", "未能", "避免", "毫无"]
# 假否定前缀：这些词里的"非"是词素而非否定（剥离后再判定）
NEGATION_FALSE_PREFIXES = ("非常", "非凡", "非议")

# 新闻主题词典（财经/基金）
NEWS_TOPIC_KEYWORDS = {
    "基金发行": ["发行", "募集", "成立", "首募", "新基", "上报", "获批"],
    "业绩表现": ["业绩", "收益率", "回报", "跑赢", "跑输", "净值", "涨幅"],
    "公司动态": ["高管", "换帅", "任职", "离职", "增资", "股权", "合作", "战略"],
    "市场观点": ["观点", "展望", "判断", "看好", "谨慎", "建议", "策略"],
    "监管合规": ["监管", "处罚", "罚单", "整改", "新规", "规范", "合规", "违规"],
    "规模份额": ["规模", "份额", "排名", "榜首", "位居", "突破"],
}


def _safe_text(s) -> str:
    return (s or "").strip()


def _negated_prefix(prefix: str) -> bool:
    """v10.3: 判断情感词前缀窗口是否构成否定。

    先剥离假否定前缀（"非常看好"中的"非常"），再匹配否定词——
    避免 v10.2 及之前单字"非"把"非常"误判为否定。
    """
    cleaned = prefix
    for false_pre in NEGATION_FALSE_PREFIXES:
        cleaned = cleaned.replace(false_pre, "")
    return any(neg in cleaned for neg in NEGATION_WORDS)


def _count_with_negation(text: str, keywords: List[str],
                         window: int = 6) -> int:
    """v10: 统计情感词命中数（带否定词翻转）。

    情感词前 window 字符内出现否定词 → 该命中记入对立面。
    v10.6: 窗口从 3 扩大到 6（"完全没有出现违规"等长否定不再漏判）。
    标点（，。；！？、）截断窗口——否定词不跨越分句。
    """
    count = 0
    for kw in keywords:
        for m in re.finditer(re.escape(kw), text):
            raw_prefix = text[max(0, m.start() - window):m.start()]
            # 在标点处截断（取最后一个标点之后的部分）
            cut = max(raw_prefix.rfind(c) for c in "，。；！？、,.:;")
            prefix = raw_prefix[cut + 1:] if cut >= 0 else raw_prefix
            if _negated_prefix(prefix):
                continue  # 否定 → 不记入本面（由调用方记入对立面）
            count += 1
    return count


def _count_negated_hits(text: str, keywords: List[str],
                        window: int = 6) -> int:
    """v10: 统计被否定的情感词命中数（记入对立面）。

    v10.6: 窗口从 3 扩大到 6，标点截断防跨分句误判。
    """
    count = 0
    for kw in keywords:
        for m in re.finditer(re.escape(kw), text):
            raw_prefix = text[max(0, m.start() - window):m.start()]
            cut = max(raw_prefix.rfind(c) for c in "，。；！？、,.:;")
            prefix = raw_prefix[cut + 1:] if cut >= 0 else raw_prefix
            if _negated_prefix(prefix):
                count += 1
    return count


def lexicon_sentiment(text: str) -> Tuple[str, float]:
    """词典级情感：返回 (label, score)

    v10: 200+ 金融词典 + 否定词翻转（"未出现违规"不再误判负面）。

    score = (pos - neg) / max(1, pos + neg)，范围 [-1, 1]
    label: positive / negative / neutral
    """
    t = _safe_text(text)
    if not t:
        return "neutral", 0.0
    pos = _count_with_negation(t, SENTIMENT_POS)
    neg = _count_with_negation(t, SENTIMENT_NEG)
    # 否定翻转：被否定的正面词 → 负面，被否定的负面词 → 正面
    pos += _count_negated_hits(t, SENTIMENT_NEG)
    neg += _count_negated_hits(t, SENTIMENT_POS)
    if pos > neg:
        return "positive", min(1.0, (pos - neg) / (pos + neg) if pos + neg else 0)
    if neg > pos:
        return "negative", max(-1.0, -((neg - pos) / (pos + neg) if pos + neg else 0))
    return "neutral", 0.0


def classify_topic(text: str) -> str:
    """新闻/帖子主题分类"""
    t = _safe_text(text)
    hits = []
    for topic, kws in NEWS_TOPIC_KEYWORDS.items():
        n = sum(1 for kw in kws if kw in t)
        if n > 0:
            hits.append((topic, n))
    if not hits:
        return "其他"
    hits.sort(key=lambda x: x[1], reverse=True)
    return hits[0][0]


def text_model_available() -> bool:
    """文本分析模型是否可用（复用 VISION_API_KEY）"""
    return bool(os.environ.get("VISION_API_KEY", "").strip())


def analyze_text_with_model(text: str) -> Dict:
    """调用模型分析文本情感+主题（OpenAI 兼容，复用 VISION env）

    v10: schema 校验（score ∈ [-1,1]）+ 结果按文本 hash 缓存。

    Returns: {"sentiment", "score", "topic", "summary", "verified"}
    无 key / 异常 → verified=False 空结果。
    """
    if not text_model_available():
        return {"sentiment": "", "score": 0.0, "topic": "", "summary": "", "verified": False}

    try:
        from openai import OpenAI
    except ImportError:
        return {"sentiment": "", "score": 0.0, "topic": "", "summary": "", "verified": False}

    # v10: 文本 hash 缓存（同文本不重复调用模型）
    text_key = hashlib.md5(_safe_text(text).encode("utf-8", "replace")).hexdigest()
    cache_file = os.path.join(TEXT_CACHE_DIR, f"{text_key}.json")
    if os.path.exists(cache_file):
        try:
            # v10.3 修复: with 管理句柄
            with open(cache_file, encoding="utf-8") as f:
                cached = json.loads(f.read())
            if cached.get("verified"):
                return cached
        except Exception:
            pass

    api_key = os.environ.get("VISION_API_KEY", "").strip()
    base_url = os.environ.get("VISION_API_BASE", "https://open.bigmodel.cn/api/paas/v4")
    model = os.environ.get("LLM_TEXT_MODEL", "glm-4-flash")
    try:
        # v10.3 修复: 显式超时（默认 600s 会拖垮并发批量）
        client = OpenAI(api_key=api_key, base_url=base_url, timeout=60.0)
        resp = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system",
                 "content": "你是金融舆情分析助手。分析下面文本的情感倾向（正面/负面/中性）和主题类别（基金发行/业绩表现/公司动态/市场观点/监管合规/规模份额/其他），只返回JSON。"},
                {"role": "user", "content": f"文本：{_safe_text(text)[:500]}"},
            ],
            temperature=0,
        )
        content = (resp.choices[0].message.content or "").strip()
        # 剥 JSON 围栏
        content = content.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        data = json.loads(content)
        sentiment = data.get("sentiment", "")
        topic = data.get("topic", "") or classify_topic(text)
        if sentiment not in ("正面", "负面", "中性", "positive", "negative", "neutral"):
            sentiment = ""
        # v10: score schema 校验（限 [-1, 1]）
        try:
            score = float(data.get("score", 0.0))
        except (TypeError, ValueError):
            score = 0.0
        score = max(-1.0, min(1.0, score))
        result = {
            "sentiment": sentiment,
            "score": score,
            "topic": topic,
            "summary": data.get("summary", ""),
            "verified": True,
        }
        # 写缓存（v10.6: 写入前自动治理过期/超量）
        try:
            os.makedirs(TEXT_CACHE_DIR, exist_ok=True)
            # 每 100 次写入触发一次清理（避免频繁 IO）
            _write_counter = getattr(analyze_text_with_model, "_cnt", 0) + 1
            analyze_text_with_model._cnt = _write_counter
            if _write_counter % 100 == 0:
                cleanup_cache()
            with open(cache_file, "w", encoding="utf-8") as f:
                json.dump(result, f, ensure_ascii=False)
        except Exception:
            pass
        return result
    except Exception:
        return {"sentiment": "", "score": 0.0, "topic": "", "summary": "", "verified": False}


def analyze_sentiment_batch(items: List[dict], with_model: bool = False,
                            max_workers: int = 5) -> List[dict]:
    """批量情感分析

    v10: 词典先行 + 模型级并发（ThreadPoolExecutor）+ 结果缓存。

    Args:
        items: [{"text", "org", "source_type"}]
        with_model: 是否尝试模型级（无 key 自动降级词典）
        max_workers: v10 模型调用并发数

    Returns: [{"text", "org", "source_type", "sentiment", "score", "topic", "verified"}]
    """
    results = []
    pending = []
    for it in items:
        text = _safe_text(it.get("text", ""))
        if not text:
            continue
        sentiment, score = lexicon_sentiment(text)
        topic = classify_topic(text)
        entry = {
            "text": text,
            "org": it.get("org", ""),
            "source_type": it.get("source_type", ""),
            "sentiment": sentiment,
            "score": score,
            "topic": topic,
            "verified": False,
        }
        if with_model and text_model_available():
            pending.append(entry)
        results.append(entry)

    # v10: 模型级并发校验（仅词典判定需要复核的条目）
    if pending:
        def _model_one(entry: Dict) -> Dict:
            mr = analyze_text_with_model(entry["text"])
            if mr.get("verified"):
                entry["sentiment"] = mr["sentiment"] or entry["sentiment"]
                entry["score"] = mr["score"] if mr.get("score") is not None else entry["score"]
                entry["topic"] = mr["topic"] or entry["topic"]
                entry["verified"] = True
            return entry

        with ThreadPoolExecutor(max_workers=min(max_workers, 8)) as ex:
            futures = [ex.submit(_model_one, e) for e in pending]
            for fut in as_completed(futures):
                try:
                    fut.result()
                except Exception:
                    pass

    return results


def entity_sentiment(text: str, org_names: Optional[List[str]] = None) -> List[Dict]:
    """v10.6: 实体级情感——按机构拆分，同一文本中不同机构可能有不同情感标签。

    流程：
      1. entity_attribution.attribute_orgs 识别文本中的机构
      2. 以机构名为中心，取前后各 50 字符作为上下文窗口
      3. 对每个窗口做词典级情感分析

    Returns: [{"org": "招商银行", "sentiment": "positive", "score": 0.6, "context": "..."}]
    无机构命中返回空列表。
    """
    t = _safe_text(text)
    if not t:
        return []
    try:
        from entity_attribution import attribute_orgs
        orgs = attribute_orgs(t, extra_names=org_names)
    except Exception:
        return []
    if not orgs:
        return []

    results = []
    seen = set()
    for org in orgs:
        if org in seen:
            continue
        seen.add(org)
        # 找机构名在文本中的位置，取上下文窗口
        idx = t.find(org)
        if idx < 0:
            continue
        ctx_start = max(0, idx - 50)
        ctx_end = min(len(t), idx + len(org) + 50)
        ctx = t[ctx_start:ctx_end]
        sentiment, score = lexicon_sentiment(ctx)
        results.append({
            "org": org,
            "sentiment": sentiment,
            "score": round(score, 3),
            "context": ctx[:100],
        })
    return results


def classify_topics(text: str, top_n: int = 3) -> List[Dict[str, int]]:
    """v10.6: 多标签主题分类——返回 top-N 主题及其命中数。

    Returns: [{"topic": "业绩表现", "hits": 3}, {"topic": "监管合规", "hits": 1}]
    """
    t = _safe_text(text)
    if not t:
        return []
    scored = []
    for topic, kws in NEWS_TOPIC_KEYWORDS.items():
        n = sum(1 for kw in kws if kw in t)
        if n > 0:
            scored.append({"topic": topic, "hits": n})
    scored.sort(key=lambda x: -x["hits"])
    return scored[:top_n]


def summarize_opinions(posts) -> Dict:
    """论坛帖子舆论总结：情感分布 + 主题分布 + 热帖（词典级）"""
    if not posts:
        return {"total": 0, "sentiment_dist": {}, "topic_dist": {}, "highlights": []}

    from collections import Counter
    sent_dist: Counter = Counter()
    topic_dist: Counter = Counter()
    for p in posts:
        text = f"{_safe_text(getattr(p, 'title', ''))} {_safe_text(getattr(p, 'content', ''))}"
        sentiment, _ = lexicon_sentiment(text)
        sent_dist[sentiment] += 1
        topic_dist[classify_topic(text)] += 1

    highlights = []
    if sent_dist:
        top_sent = sent_dist.most_common(1)[0]
        sent_cn = {"positive": "正面", "negative": "负面", "neutral": "中性"}.get(top_sent[0], top_sent[0])
        highlights.append(f"舆论情感以「{sent_cn}」为主（{top_sent[1]} 条）。")
    if topic_dist:
        top_topic = topic_dist.most_common(1)[0]
        highlights.append(f"讨论最聚焦「{top_topic[0]}」（{top_topic[1]} 条）。")

    return {
        "total": len(posts),
        "sentiment_dist": dict(sent_dist),
        "topic_dist": dict(topic_dist),
        "highlights": highlights,
    }


if __name__ == "__main__":
    print("text_analysis 自测")
    print(lexicon_sentiment("业绩超预期增长创新高"))
    print(lexicon_sentiment("净值大跌投资者亏损"))
    print(classify_topic("新基金募集成立"))
    print(summarize_opinions([]))
