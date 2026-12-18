# -*- coding: utf-8 -*-
"""
selfcheck.py - 文档 ↔ 代码一致性对账闸（v10.8 新增）

这个 skill 反复出现过同一类问题：能力写进了文档，代码里却没有 / 已经变了。
v10.8 一次性体检就抓到 274 vs 272、200 vs 198、36 vs 35、11 vs 13、151 vs 198、
210 vs 272、以及一个 import 不存在的函数的 MCP 工具。靠人眼防不住，于是有了本闸。

检查项（每项一条 Check，失败即 FAIL）：
  1. 版本号：SKILL.md frontmatter / 一级标题 / mcp_server.SERVER_VERSION 三处一致
  2. 数据源计数：文档里所有"N 个数据源 / N 家 APP / N 家官网…"等于 source_stats()
  3. Word 板块数：文档 N 大板块 == word_exporter.SECTION_COUNT
  4. diff 变化类型数：文档"N 类变化" == len(CHANGE_TYPE_CN)
  5. MCP 工具：文档工具数 == len(TOOLS_REGISTRY)，且文档表格里出现的工具名都在注册表里
  6. CLI flag：SKILL.md 写到的 --xxx 必须都在 run.py argparse 里（mcp_server 的同理）
  7. 依赖：requirements.txt 能被 pip 解析，且包集合 == deps.ALL_DEPS 的 value 集合
  8. 交付卫生：源码树无 __pycache__ / *.pyc / .pytest_cache / *.zip / 常见二进制
  9. agents/openai.yaml 的数据源计数与短描述长度

用法：
  python scripts/selfcheck.py            # 全量检查，失败退出码 1
  python scripts/selfcheck.py --json     # 机器可读输出
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List

sys.dont_write_bytecode = True

SCRIPTS_DIR = Path(__file__).resolve().parent
BASE_DIR = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

SKILL_MD = BASE_DIR / "SKILL.md"
OPENAI_YAML = BASE_DIR / "agents" / "openai.yaml"
REQUIREMENTS = SCRIPTS_DIR / "requirements.txt"

# run.py 之外还允许这些 flag（属于其他入口脚本）
EXTRA_ALLOWED_FLAGS = {
    "--port", "--transport", "--test", "--host",       # mcp_server.py
    "--build", "--include-tessdata", "--skip-selfcheck",  # package_build.py
    "--json",                                           # selfcheck.py
    "--include-venv", "--dry-run",                      # cleanup_cache.py
}


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""

    def to_dict(self):
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def _skill_body() -> str:
    """SKILL.md 去掉 frontmatter 的正文（frontmatter 单独按字段查）"""
    text = _read(SKILL_MD)
    parts = text.split("---", 2)
    return parts[2] if len(parts) >= 3 else text


# ============================================================
# 1. 版本号
# ============================================================
def check_version() -> Check:
    meta = _read(SKILL_MD).split("---")[1] if _read(SKILL_MD).count("---") >= 2 else ""
    m = re.search(r'^version:\s*"?(\d+\.\d+\.\d+)"?', meta, re.M)
    fm = m.group(1) if m else "?"
    title = re.search(r"^# .*?（v(\d+\.\d+)", _skill_body(), re.M)
    ttl = title.group(1) if title else "?"
    try:
        import mcp_server
        srv = mcp_server.SERVER_VERSION
    except Exception as e:
        srv = f"import失败:{e}"
    # frontmatter 是 x.y.z，标题只写到 x.y
    ok = fm != "?" and ttl.startswith(fm.rsplit(".", 1)[0]) and str(srv) == fm
    return Check("版本号三处一致", ok,
                 f"frontmatter={fm} 标题v={ttl} mcp_server={srv}")


# ============================================================
# 2. 数据源计数
# ============================================================
def check_source_counts() -> Check:
    import app_registry as ar
    st = ar.source_stats()
    total = st["total"]
    apps = st["by_source_type"].get("app", 0)
    web = st["by_source_type"].get("website", 0)
    media = st["by_source_type"].get("media", 0)
    forum = st["by_source_type"].get("forum", 0)
    social = st["by_source_type"].get("social", 0)
    searchable = st["searchable_count"]

    doc = _read(SKILL_MD) + "\n" + _read(OPENAI_YAML)
    bad: List[str] = []

    for pat, truth, label in [
        (r"(\d+)\s*个数据源", total, "数据源总数"),
        (r"(\d+)\s*家金融\s*APP", apps, "APP 数"),
        (r"APP\s*名单\s*(\d+)\s*家", apps, "APP 数"),
        (r"(\d+)\s*APP\s*\+", apps, "APP 数(明细)"),
        (r"官网\s*(\d+)\s*家", web, "官网数"),
        (r"(\d+)\s*家机构官网", web, "官网数"),
        (r"机构官网（website，(\d+)\s*家）", web, "官网数"),
        (r"(\d+)\s*家财经媒体", media, "媒体数"),
        (r"财经媒体（media，(\d+)\s*家）", media, "媒体数"),
        (r"(\d+)\s*家财经论坛", forum, "论坛数"),
        (r"财经论坛（forum，(\d+)\s*家）", forum, "论坛数"),
        (r"自媒体（social，(\d+)\s*个）", social, "自媒体数"),
        (r"(\d+)\s*个带站内检索的源", searchable, "可定向搜索源数"),
        (r"(\d+)\s*源\s*search_url", searchable, "可定向搜索源数"),
    ]:
        for got in re.findall(pat, doc):
            if int(got) != truth:
                bad.append(f"{label} 文档写 {got}，实际 {truth}")

    return Check("数据源计数 == 注册表", not bad,
                 f"实际 {st['headline']}；" + ("; ".join(sorted(set(bad))) if bad else "文档一致"))


# ============================================================
# 3. Word 板块数
# ============================================================
def check_section_count() -> Check:
    import word_exporter as we
    src = _read(SCRIPTS_DIR / "word_exporter.py")
    truth = we.SECTION_COUNT

    bad: List[str] = []
    # 板块表本身不能是写死的清单：每一条都要在导出代码里真能找到
    for title in we.TOP_LEVEL_SECTIONS:
        if f'"{title}' not in src:
            bad.append(f"TOP_LEVEL_SECTIONS 写了 {title!r} 但 word_exporter 里没有对应标题")

    doc = _skill_body()
    for n in {int(x) for x in re.findall(r"(\d+)\s*大板块", doc)}:
        if n != truth:
            bad.append(f"文档写 {n} 大板块，实际 {truth}")

    return Check("Word 板块数 == word_exporter", not bad,
                 "; ".join(bad) or f"{truth} 板块，板块表与源码/文档一致")


# ============================================================
# 4. diff 变化类型数
# ============================================================
def check_change_types() -> Check:
    from diff_engine import CHANGE_TYPE_CN
    truth = len(CHANGE_TYPE_CN)
    doc = _skill_body()
    bad = [f"文档写 {n} 类变化，实际 CHANGE_TYPE_CN 有 {truth}"
           for n in {int(x) for x in re.findall(r"(\d+)\s*类变化", doc)} if n != truth]
    return Check("diff 变化类型数 == 代码", not bad, "; ".join(bad) or f"{truth} 类")


# ============================================================
# 5. MCP 工具
# ============================================================
def check_mcp_tools() -> Check:
    import mcp_server as ms
    registered = set(ms.TOOLS_REGISTRY)
    truth_n = len(registered)
    doc = _read(SKILL_MD)

    bad: List[str] = []
    for n in {int(x) for x in re.findall(r"(\d+)\s*个(?:只读)?工具", doc)}:
        if n != truth_n:
            bad.append(f"文档写 {n} 个工具，实际注册 {truth_n} 个")

    # 文档"MCP 工具"表里以反引号列出的工具名必须真实存在
    known_non_tools = {
        "list_sources", "get_source_config", "resolve_apps", "check_env",
        "preview_scope", "list_recent_runs", "list_search_sources",
        "attribute_orgs", "list_presets", "source_health_summary",
    }
    documented = {t for t in registered | known_non_tools if f"`{t}`" in doc}
    ghost = sorted(t for t in documented if t not in registered)
    if ghost:
        bad.append(f"文档提到但注册表没有: {ghost}")
    missing = sorted(registered - documented)
    if missing:
        bad.append(f"注册表有但文档没写: {missing}")

    # 每个工具都要有 schema 且可 JSON 序列化
    try:
        payload = json.dumps(ms.list_tools(), ensure_ascii=False)
        if len(json.loads(payload)["tools"]) != truth_n:
            bad.append("list_tools() 返回数量与注册表不符")
    except Exception as e:
        bad.append(f"list_tools() 无法 JSON 序列化: {e}")

    return Check("MCP 工具 == 文档", not bad, f"{truth_n} 工具；" + ("; ".join(bad) or "一致"))


# ============================================================
# 6. CLI flag
# ============================================================
def _argparse_flags(script: Path) -> set:
    text = _read(script)
    return set(re.findall(r'add_argument\(\s*"--([a-z][a-z0-9-]*)"', text))


def check_cli_flags() -> Check:
    run_flags = {"--" + f for f in _argparse_flags(SCRIPTS_DIR / "run.py")}
    mcp_flags = {"--" + f for f in _argparse_flags(SCRIPTS_DIR / "mcp_server.py")}
    live = run_flags | mcp_flags | EXTRA_ALLOWED_FLAGS
    doc = _skill_body()
    cited = set(re.findall(r'(?<![\w-])(--[a-z][a-z0-9-]*)', doc))
    ghost = sorted(cited - live)
    return Check("文档 CLI flag 均存在", not ghost,
                 f"文档 {len(cited)} 个 flag；" + (f"代码里不存在: {ghost}" if ghost else "全部存在"))


# ============================================================
# 7. 依赖清单
# ============================================================
def check_requirements() -> Check:
    from deps import ALL_DEPS
    declared = set(ALL_DEPS.values())

    lines = [ln.strip() for ln in _read(REQUIREMENTS).splitlines() if ln.strip()]
    req_lines = [ln for ln in lines if not ln.startswith("#")]
    bad: List[str] = []

    for ln in req_lines:
        # 交给 pip 的语法自查：必须是 名称[可选](版本比较)版本 的形式
        if not re.fullmatch(r"[A-Za-z0-9._\-]+(\[[A-Za-z0-9,._\-]+\])?"
                            r"(==|>=|<=|~=|>|<)[0-9][0-9A-Za-z.\-_]*", ln):
            bad.append(f"无法被 pip 解析的行: {ln!r}")

    pkgs = {re.split(r"[\[=<>~!]", ln)[0].lower() for ln in req_lines}
    expected = {p.lower() for p in declared}
    if pkgs - expected:
        bad.append(f"requirements 多写: {sorted(pkgs - expected)}")
    if expected - pkgs:
        bad.append(f"requirements 漏写: {sorted(expected - pkgs)}")

    return Check("requirements ↔ deps.py", not bad,
                 f"{len(expected)} 个包；" + ("; ".join(bad) or "同步"))


# ============================================================
# 8. 交付卫生
# ============================================================
BINARY_SUFFIX = {".pyc", ".so", ".dll", ".exe", ".zip", ".gz", ".png", ".jpg",
                 ".jpeg", ".gif", ".db", ".sqlite", ".whl", ".7z", ".mp4"}
BIDDEN_DIRS = {"__pycache__", ".pytest_cache", ".git", ".idea", "node_modules"}


def check_hygiene() -> Check:
    bad: List[str] = []
    for p in BASE_DIR.rglob("*"):
        if p.is_dir():
            continue
        rel = p.relative_to(BASE_DIR)
        if rel.parts and rel.parts[0] == ".git":
            continue  # 仓库自身的 Git 元数据不属于交付内容
        if any(part in BIDDEN_DIRS for part in rel.parts):
            bad.append(f"缓存目录残留: {rel}")
            continue
        if p.suffix.lower() in BINARY_SUFFIX:
            # 运行期产物目录（data/ assets/）不属于交付内容，跳过
            if rel.parts and rel.parts[0] in ("data", "assets"):
                continue
            bad.append(f"二进制文件在包内: {rel}")
    return Check("源码树零缓存零二进制", not bad,
                 "; ".join(bad[:6]) or f"扫描 {BASE_DIR.name}/ 干净")


# ============================================================
# 9. agents/openai.yaml
# ============================================================
def check_openai_yaml() -> Check:
    import app_registry as ar
    text = _read(OPENAI_YAML)
    if not text:
        return Check("agents/openai.yaml", False, "文件缺失")
    bad: List[str] = []
    truth = ar.source_stats()["total"]
    for n in {int(x) for x in re.findall(r"(\d+)\s*个数据源", text)}:
        if n != truth:
            bad.append(f"short_description 写 {n} 个数据源，实际 {truth}")
    if "display_name" not in text or "short_description" not in text:
        bad.append("缺 display_name / short_description 字段")
    m = re.search(r'short_description:\s*"([^"]*)"', text)
    if m:
        n = len(m.group(1))
        if n > 320:
            bad.append(f"short_description {n} 字，过长（建议 ≤320）")
    return Check("openai.yaml 计数与字段", not bad, "; ".join(bad) or f"{truth} 个数据源，字段齐")


# ============================================================
# 汇总
# ============================================================
def check_all() -> List[Check]:
    checks: List[Check] = []
    runners = [check_version, check_source_counts, check_section_count,
               check_change_types, check_mcp_tools, check_cli_flags,
               check_requirements, check_hygiene, check_openai_yaml]
    for fn in runners:
        try:
            checks.append(fn())
        except Exception as e:
            checks.append(Check(fn.__doc__ or fn.__name__, False, f"检查本身崩溃: {e!r}"))
    return checks


def main():
    parser = argparse.ArgumentParser(description="app-home-monitor 文档↔代码对账闸")
    parser.add_argument("--json", action="store_true", help="机器可读输出")
    args = parser.parse_args()

    checks = check_all()
    failed = [c for c in checks if not c.ok]

    if args.json:
        print(json.dumps([c.to_dict() for c in checks], ensure_ascii=False, indent=2))
    else:
        print("=" * 64)
        print("  app-home-monitor 文档 ↔ 代码对账")
        print("=" * 64)
        for c in checks:
            print(f"  {'✅' if c.ok else '❌'} {c.name}")
            if c.detail:
                print(f"       {c.detail}")
        print("-" * 64)
        print(f"  {len(checks) - len(failed)}/{len(checks)} 通过"
              + (f"，{len(failed)} 项待修" if failed else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
