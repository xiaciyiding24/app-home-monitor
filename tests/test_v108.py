# -*- coding: utf-8 -*-
"""test_v108.py - v10.8 升级项防回归测试

覆盖 v10.8 的三类改动：
1. 定时兜底 cron_fallback（标准库 5 段 cron，不装 croniter 也能用 --schedule）
2. 只读 MCP 能力：build_source_health_from_storage 实现 + 4 个新工具 + stdio 帧契约
3. 文档↔代码对账闸 selfcheck（正例全绿 + 改坏文档必须变红）

MCP stdio 一律做子进程端到端测试：进程内调用 handle_request 测不出"帧根本发不到
stdout"这类致命 bug（stdout 被 print 污染 / 导入期改道都会静默失联）。
"""

from __future__ import annotations

import io
import json
import contextlib
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SCRIPTS_DIR))


# ============================================================
# 1. cron_fallback
# ============================================================
class TestCronParseField:
    def test_star(self):
        from cron_fallback import parse_field
        assert parse_field("*", 0, 5) == set(range(6))

    def test_single_and_list(self):
        from cron_fallback import parse_field
        assert parse_field("3", 0, 59) == {3}
        assert parse_field("1,5,9", 0, 59) == {1, 5, 9}

    def test_range_and_step(self):
        from cron_fallback import parse_field
        assert parse_field("0-3", 0, 5) == {0, 1, 2, 3}
        assert parse_field("*/15", 0, 59) == {0, 15, 30, 45}
        assert parse_field("10-30/10", 0, 59) == {10, 20, 30}

    def test_names(self):
        from cron_fallback import DOW_NAMES, MONTH_NAMES, parse_field
        assert parse_field("JAN,FEB", 1, 12, names=MONTH_NAMES, field="month") == {1, 2}
        assert parse_field("dec", 1, 12, names=MONTH_NAMES, field="month") == {12}
        assert parse_field("MON-FRI", 0, 7, names=DOW_NAMES, field="day-of-week") == {1, 2, 3, 4, 5}

    def test_out_of_range_raises(self):
        from cron_fallback import CronExprError, parse_field
        with pytest.raises(CronExprError):
            parse_field("61", 0, 59, field="minute")
        with pytest.raises(CronExprError):
            parse_field("0-70", 0, 59, field="minute")

    def test_step_zero_raises(self):
        """*/0 会让 range 抛 ValueError，必须翻译成人类能懂的表达式错误"""
        from cron_fallback import CronExprError, parse_field
        with pytest.raises(CronExprError):
            parse_field("*/0", 0, 59, field="minute")

    def test_garbage_raises(self):
        from cron_fallback import CronExprError, parse_field
        for bad in ("", "abc", "1-", "1,,2"):
            with pytest.raises(CronExprError):
                parse_field(bad, 0, 59, field="minute")


class TestCronNextRun:
    def test_field_count_validated(self):
        from cron_fallback import CronExprError, parse_cron
        for bad in ("* * *", "* * * * * *"):
            with pytest.raises(CronExprError):
                parse_cron(bad)

    def test_dow_seven_is_sunday(self):
        """cron 里 7 与 0 同为周日，两者必须等价"""
        from cron_fallback import parse_cron
        assert parse_cron("0 9 * * 7")["dow"] == parse_cron("0 9 * * 0")["dow"] == {0}

    def test_every_day_at_0930(self):
        from cron_fallback import next_run
        base = datetime(2026, 10, 15, 9, 0)
        assert next_run("30 9 * * *", base) == datetime(2026, 10, 15, 9, 30)
        # 已过当天 09:30 → 次日
        base2 = datetime(2026, 10, 15, 9, 30)
        assert next_run("30 9 * * *", base2) == datetime(2026, 10, 16, 9, 30)

    def test_month_rollover(self):
        from cron_fallback import next_run
        base = datetime(2026, 1, 31, 23, 59)
        assert next_run("0 0 1 * *", base) == datetime(2026, 2, 1, 0, 0)

    def test_year_rollover(self):
        from cron_fallback import next_run
        base = datetime(2026, 12, 31, 23, 30)
        assert next_run("15 0 1 1 *", base) == datetime(2027, 1, 1, 0, 15)

    def test_weekday_only(self):
        from cron_fallback import next_run
        # 2026-10-17 是周六
        got = next_run("0 8 * * 1-5", datetime(2026, 10, 17, 0, 0))
        assert got == datetime(2026, 10, 19, 8, 0)   # 周一
        assert got.weekday() == 0

    def test_vixie_dom_dow_or(self):
        """dom 与 dow 同时受限时取并集（Vixie cron 语义，不是交集）"""
        from cron_fallback import next_run
        # 1 号 或 周一，00:00；2026-11-02 是周一，2026-11-01 是周日
        base = datetime(2026, 10, 31, 0, 0)
        assert next_run("0 0 1 * 1", base) == datetime(2026, 11, 1, 0, 0)
        base2 = datetime(2026, 11, 1, 0, 0)
        assert next_run("0 0 1 * 1", base2) == datetime(2026, 11, 2, 0, 0)

    def test_dom_dow_star_not_affected_by_or(self):
        """任一字段为 * 时退化为普通与逻辑"""
        from cron_fallback import next_run
        assert next_run("0 0 13 * *", datetime(2026, 10, 14, 0, 0)) == \
            datetime(2026, 11, 13, 0, 0)

    def test_never_fires_raises(self):
        from cron_fallback import CronExprError, next_run
        with pytest.raises(CronExprError):
            next_run("0 0 30 2 *", datetime(2026, 10, 15, 0, 0))   # 2 月 30 日

    def test_is_available_shape(self):
        from cron_fallback import is_available
        assert isinstance(is_available(), bool)


class TestCronCrossCheckWithCroniter:
    """装了 croniter 时，兜底实现必须与它给出同一个下次触发时间"""

    @pytest.mark.parametrize("expr", [
        "*/15 * * * *",
        "30 9 * * 1-5",
        "0 0 1 * *",
        "0 8 * * 0",
        "0 8 * * 7",
        "0 0 1 * 1",
        "5 4 * * 2-6",
        "0 12 */2 * *",
        "0 0 13 * 5",
        "30 6,18 * * *",
        "0 0 1,15 * *",
        "0 */6 * * *",
        "59 23 31 12 *",
        "0 0 29 2 *",
        "15 9 1 * MON",
        "0 22 * * 1-5",
        "*/7 */3 * * *",
        "0 0 1 1,7 *",
    ])
    def test_same_next_run_as_croniter(self, expr):
        pytest.importorskip("croniter")
        from croniter import croniter as CronIter
        from cron_fallback import next_run
        base = datetime(2026, 10, 15, 9, 30)
        mine = next_run(expr, base)
        theirs = CronIter(expr, base).get_next(datetime).replace(second=0, microsecond=0)
        assert mine == theirs, f"{expr}: 兜底={mine} croniter={theirs}"


class TestSchedulerUsesFallback:
    """croniter 缺席时 Scheduler 必须走标准库兜底，而不是抛 ImportError"""

    def test_next_run_without_croniter(self, monkeypatch):
        # sys.modules 里放 None 会让 `import croniter` 直接 ImportError（官方推荐做法）
        monkeypatch.setitem(sys.modules, "croniter", None)
        import scheduler
        obj = scheduler.Scheduler("30 9 * * *", apps_spec="all")
        assert obj._next_run(datetime(2026, 10, 15, 8, 0)) == \
            datetime(2026, 10, 15, 9, 30)

    def test_run_logs_config_error_on_bad_expr(self, monkeypatch, tmp_path):
        """兜底解析器不认的语法（L/W/#），未装 croniter 时要早失败并写健康状态，
        而不是起一个永远不触发的僵尸循环"""
        monkeypatch.setitem(sys.modules, "croniter", None)
        import scheduler
        monkeypatch.setattr(scheduler, "SCHEDULER_LOG_DIR", tmp_path)
        scheduler.Scheduler("0 9 * * MON#2", apps_spec="all").run()
        health = json.loads((tmp_path / "health.json").read_text(encoding="utf-8"))
        assert health["status"] == "config_error"
        assert health["cron"] == "0 9 * * MON#2"

    def test_next_run_matches_croniter_when_present(self):
        pytest.importorskip("croniter")
        import scheduler
        from croniter import croniter
        base = datetime(2026, 10, 16, 7, 0)      # 周五 07:00 → 下一个工作日 06:15
        for expr in ("15 6 * * 1-5", "*/20 * * * *", "0 0 1 * *"):
            mine = scheduler.Scheduler(expr, apps_spec="all")._next_run(base)
            theirs = croniter(expr, base).get_next(datetime).replace(
                second=0, microsecond=0)
            assert mine == theirs, f"{expr}: 兜底={mine} croniter={theirs}"


# ============================================================
# 2. 源健康度（纯历史视角）
# ============================================================
def _make_db(tmp_path):
    from storage import RunStorage
    return RunStorage(str(tmp_path / "monitor.db"))


def _seed_status(storage, key, name, oks, start_day=10, source_type="app", category="券商"):
    """把一个源最近若干次的成败写进库：oks 从早到晚"""
    from storage import SourceStatusRecord
    for i, ok in enumerate(oks):
        ts = f"2026-10-{start_day + i:02d}T08:00:00"
        run_id = storage.insert_run(apps_spec=key, ts=ts, source_type=source_type)
        storage.insert_source_status(run_id, [SourceStatusRecord(
            source_key=key, source_name=name, source_type=source_type,
            category=category, ok=ok,
            error_type="" if ok else "network",
            error_text="" if ok else "Timeout 30000ms exceeded",
            ts=ts,
        )])


class TestSourceHealthFromStorage:
    def test_function_exists(self):
        """v10.7 的 MCP 工具 import 了一个不存在的函数，调用必崩 —— 防回退"""
        from crawl_health import build_source_health_from_storage
        assert callable(build_source_health_from_storage)

    def test_same_shape_with_real_db(self, tmp_path):
        from crawl_health import build_source_health, build_source_health_from_storage
        storage = _make_db(tmp_path)
        _seed_status(storage, "huatai", "华泰证券", [True, True, False])
        report = build_source_health_from_storage(storage)
        in_mem = build_source_health([])
        extra = set(report) - set(in_mem)
        assert extra == {"scope"}
        assert report["scope"] == "storage"
        storage.close()

    def test_consecutive_failures_and_rate(self, tmp_path):
        from crawl_health import build_source_health_from_storage, DEGRADED_THRESHOLD
        storage = _make_db(tmp_path)
        _seed_status(storage, "bad_source", "常年失败源", [True, False, False, False])
        _seed_status(storage, "good_source", "健康源", [True, True, True])
        report = build_source_health_from_storage(storage)
        by_key = {r["source_key"]: r for r in report["records"]}

        assert by_key["bad_source"]["consecutive_failures"] == 3
        assert by_key["bad_source"]["recent_success_rate"] == 0.25
        assert by_key["bad_source"]["ok"] is False
        assert by_key["bad_source"]["error_type"] == "network"
        assert by_key["good_source"]["consecutive_failures"] == 0
        assert by_key["good_source"]["ok"] is True
        assert len(report["degraded_sources"]) == (3 >= DEGRADED_THRESHOLD)
        assert report["total_sources"] == 2
        assert report["fail_count"] == 1
        assert report["error_type_distribution"].get("network") == 1
        storage.close()

    def test_degraded_threshold_and_recommendation(self, tmp_path):
        from crawl_health import build_source_health_from_storage
        storage = _make_db(tmp_path)
        _seed_status(storage, "s1", "源一", [False, False, False])
        report = build_source_health_from_storage(storage, degraded_threshold=3)
        assert [d["source_key"] for d in report["degraded_sources"]] == ["s1"]
        assert report["recommendations"]["s1"]
        # 阈值放宽到 4 就不该有降级源
        loose = build_source_health_from_storage(storage, degraded_threshold=4)
        assert loose["degraded_sources"] == []
        storage.close()

    def test_source_type_filter(self, tmp_path):
        from crawl_health import build_source_health_from_storage
        storage = _make_db(tmp_path)
        _seed_status(storage, "app1", "APP源", [True, False])
        _seed_status(storage, "media1", "媒体源", [True, False], source_type="media")
        only_media = build_source_health_from_storage(storage, source_type="media")
        assert {r["source_key"] for r in only_media["records"]} == {"media1"}
        storage.close()

    def test_empty_db_is_not_an_error(self, tmp_path):
        from crawl_health import build_source_health_from_storage
        storage = _make_db(tmp_path)
        report = build_source_health_from_storage(storage)
        assert report["total_sources"] == 0
        assert report["success_rate"] == 1.0
        storage.close()

    def test_broken_storage_fails_open(self):
        from crawl_health import build_source_health_from_storage

        class Boom:
            def get_recent_source_status(self, *a, **k):
                raise RuntimeError("表不存在")

        report = build_source_health_from_storage(Boom())
        assert report["total_sources"] == 0


# ============================================================
# 3. MCP 新工具 + stdio
# ============================================================
class TestMcpNewTools:
    @pytest.mark.parametrize("tool,args", [
        ("query_window", {}),
        ("diff_runs_summary", {"base_run_id": 1, "new_run_id": 2}),
        ("app_trend", {"app_key": "huatai"}),
        ("competitor_trend", {}),
    ])
    def test_missing_db_fails_open(self, tool, args):
        """只读工具遇到没有库时必须返回 ok:false，而不是抛异常打断会话"""
        from mcp_server import call_tool
        r = call_tool(tool, {**args, "db_path": str(Path("nope") / "absent.db")})
        assert r["ok"] is False
        assert r["error_code"] == "DB_NOT_FOUND"

    def test_registered_and_documented(self):
        from mcp_server import TOOLS_REGISTRY
        for name in ("query_window", "diff_runs_summary", "app_trend", "competitor_trend"):
            spec = TOOLS_REGISTRY[name]
            assert callable(spec["func"])
            assert spec["description"]
            assert spec["input_schema"]["type"] == "object"

    def test_total_tools_is_14(self):
        from mcp_server import TOOLS_REGISTRY, list_tools
        assert len(TOOLS_REGISTRY) == 14
        assert len(list_tools()["tools"]) == 14

    def test_query_window_on_seeded_db(self, tmp_path):
        from mcp_server import query_window
        storage = _make_db(tmp_path)
        _seed_status(storage, "huatai", "华泰证券", [True, False])
        storage.close()
        r = query_window(since="2026-10-01", until="2026-10-31",
                         db_path=str(tmp_path / "monitor.db"))
        assert r["ok"] is True
        assert r["run_count"] == 2
        assert r["since"].startswith("2026-10-01")

    def test_query_window_render_text(self, tmp_path):
        from mcp_server import query_window
        storage = _make_db(tmp_path)
        storage.insert_run(apps_spec="all", ts="2026-10-12T08:00:00")
        storage.close()
        r = query_window(db_path=str(tmp_path / "monitor.db"), render_text=True)
        assert r["ok"] is True
        assert isinstance(r.get("text"), str)

    def test_diff_runs_summary_on_seeded_db(self, tmp_path):
        from storage import FrameRecord
        from mcp_server import diff_runs_summary
        storage = _make_db(tmp_path)
        r1 = storage.insert_run(apps_spec="huatai", ts="2026-10-10T08:00:00")
        storage.bulk_insert_frames(r1, [
            FrameRecord(app_key="huatai", app_name="华泰证券", frame_index=0,
                        image_url="http://a/1.jpg"),
        ])
        r2 = storage.insert_run(apps_spec="huatai", ts="2026-10-11T08:00:00")
        storage.bulk_insert_frames(r2, [
            FrameRecord(app_key="huatai", app_name="华泰证券", frame_index=0,
                        image_url="http://a/2.jpg"),
        ])
        storage.close()

        out = diff_runs_summary(base_run_id=r1, new_run_id=r2,
                                db_path=str(tmp_path / "monitor.db"))
        assert out["ok"] is True
        assert out["total"] == len(out["items"]) or out["total"] >= len(out["items"])
        assert isinstance(out["by_change_type"], dict)
        assert json.dumps(out, ensure_ascii=False)      # 必须可序列化

    def test_app_trend_empty_key_rejected(self, tmp_path):
        from mcp_server import app_trend
        storage = _make_db(tmp_path)
        storage.close()
        r = app_trend(app_key="  ", db_path=str(tmp_path / "monitor.db"))
        assert r["ok"] is False and r["error_code"] == "EMPTY_KEY"

    def test_app_trend_and_competitor_trend_run(self, tmp_path):
        from storage import FrameRecord
        from mcp_server import app_trend, competitor_trend
        storage = _make_db(tmp_path)
        for day in (10, 11, 12):
            rid = storage.insert_run(apps_spec="huatai", ts=f"2026-10-{day}T08:00:00")
            storage.bulk_insert_frames(rid, [
                FrameRecord(app_key="huatai", app_name="华泰证券",
                            frame_index=i, image_url=f"http://a/{day}{i}.jpg")
                for i in range(2)
            ])
        storage.close()
        db = str(tmp_path / "monitor.db")

        t = app_trend(app_key="huatai", db_path=db, n_runs=5)
        assert t["ok"] is True
        c = competitor_trend(db_path=db, max_runs=8)
        assert c["ok"] is True
        assert json.dumps(c, ensure_ascii=False)

    def test_tools_do_not_leave_storage_open(self, tmp_path):
        """回归：三个读库工具有异常路径没 close，Windows 上会锁住临时目录"""
        import gc
        from mcp_server import list_recent_runs, preview_scope, source_health_summary
        storage = _make_db(tmp_path)
        storage.insert_run(apps_spec="all", ts="2026-10-10T08:00:00")
        storage.close()
        db = str(tmp_path / "monitor.db")

        for fn, kwargs in ((list_recent_runs, {}),
                           (preview_scope, {"spec": "huatai"}),
                           (source_health_summary, {})):
            fn(db_path=db, **kwargs)
        gc.collect()
        import shutil
        shutil.rmtree(tmp_path)      # 句柄没释放时这里会报错


class TestMcpStdioFrames:
    def _frames(self, reqs):
        from mcp_server import handle_stdio_request
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            for r in reqs:
                handle_stdio_request(r)
        return [json.loads(ln) for ln in buf.getvalue().splitlines() if ln.strip()], buf.getvalue()

    def test_initialize_handshake(self):
        frames, _ = self._frames([{"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                   "params": {"protocolVersion": "2024-11-05",
                                              "capabilities": {},
                                              "clientInfo": {"name": "t", "version": "1"}}}])
        assert len(frames) == 1
        res = frames[0]["result"]
        assert frames[0]["id"] == 1
        assert res["serverInfo"]["name"] == "app-home-monitor"
        assert res["protocolVersion"] == "2024-11-05"
        assert "tools" in res["capabilities"]

    def test_notification_gets_no_reply(self):
        """通知不能回响应，否则客户端会把多余帧当错包"""
        frames, raw = self._frames([
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "notifications/cancelled"},
        ])
        assert frames == [] and raw == ""

    def test_tools_list_shape(self):
        frames, _ = self._frames([{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}])
        tools = frames[0]["result"]["tools"]
        assert len(tools) == 14
        for t in tools:
            assert {"name", "description", "inputSchema"} <= set(t)
            assert isinstance(t["inputSchema"], dict)

    def test_tools_call_wraps_result_in_text(self):
        frames, _ = self._frames([
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "list_sources", "arguments": {"limit": 2}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "nope", "arguments": {}}},
        ])
        ok = frames[0]["result"]
        assert ok["isError"] is False
        assert ok["content"][0]["type"] == "text"
        assert json.loads(ok["content"][0]["text"])["ok"] is True

        err = frames[1]["result"]
        assert err["isError"] is True
        assert json.loads(err["content"][0]["text"])["ok"] is False

    def test_ping_and_empty_lists(self):
        frames, _ = self._frames([
            {"jsonrpc": "2.0", "id": 5, "method": "ping"},
            {"jsonrpc": "2.0", "id": 6, "method": "resources/list"},
            {"jsonrpc": "2.0", "id": 7, "method": "prompts/list"},
        ])
        assert frames[0]["result"] == {}
        assert frames[1]["result"] == {"resources": []}
        assert frames[2]["result"] == {"prompts": []}

    def test_unknown_method_is_jsonrpc_error(self):
        frames, _ = self._frames([{"jsonrpc": "2.0", "id": 9, "method": "completions/complete"}])
        assert frames[0]["error"]["code"] == -32601

    def test_one_frame_per_line_no_embedded_newline(self):
        from mcp_server import SERVER_VERSION
        frames, raw = self._frames([{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}])
        assert raw.endswith("\n") and "\n\n" not in raw
        assert SERVER_VERSION in frames[0]["result"]["serverInfo"]["version"]


class TestMcpStdioSubprocess:
    """子进程端到端：stdout 必须只有 JSON-RPC 帧，人类可读输出全部走 stderr"""

    def _run_stdio(self, lines):
        code = (
            "import sys; sys.path.insert(0, %r)\n"
            "import mcp_server\n"
            "mcp_server.run_stdio_fallback()\n"
        ) % str(SCRIPTS_DIR)
        return subprocess.run([sys.executable, "-c", code],
                              input="\n".join(json.dumps(x) for x in lines) + "\n",
                              capture_output=True, text=True, timeout=120,
                              cwd=str(BASE_DIR))

    def test_stdout_is_pure_jsonrpc(self):
        reqs = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                        "clientInfo": {"name": "pytest", "version": "1"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "resolve_apps", "arguments": {"spec": "不存在的东西"}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
             "params": {"name": "list_sources", "arguments": {"limit": 3}}},
        ]
        proc = self._run_stdio(reqs)
        assert proc.returncode == 0, proc.stderr[-800:]

        lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
        assert len(lines) == 4                      # 4 个请求有 id，通知不回
        parsed = [json.loads(ln) for ln in lines]   # 任一行不是 JSON 就在这里炸
        assert [p["id"] for p in parsed] == [1, 2, 3, 4]
        assert len(parsed[1]["result"]["tools"]) == 14

        # resolve_apps 收到未知 token 会告警：告警必须在 stderr，不能污染 stdout
        payload = json.loads(parsed[2]["result"]["content"][0]["text"])
        assert "不存在的东西" in json.dumps(payload, ensure_ascii=False) or payload.get("ok") is True
        assert "未识别" in proc.stderr or proc.stderr.strip() != ""

    def test_no_traceback_on_stderr(self):
        proc = self._run_stdio([{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}])
        assert "Traceback" not in proc.stderr

    def test_bad_line_does_not_kill_server(self):
        """客户端发了半截 JSON，服务不能退出"""
        code = (
            "import sys; sys.path.insert(0, %r)\n"
            "import mcp_server\n"
            "mcp_server.run_stdio_fallback()\n"
        ) % str(SCRIPTS_DIR)
        stdin = "{not json at all}\n" + \
            json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"}) + "\n"
        proc = subprocess.run([sys.executable, "-c", code], input=stdin,
                              capture_output=True, text=True, timeout=120, cwd=str(BASE_DIR))
        assert proc.returncode == 0
        frames = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
        assert frames == [{"jsonrpc": "2.0", "id": 7, "result": {}}]

    def test_stdio_works_without_mcp_sdk(self):
        """回归 v10.7：run_mcp_stdio 在 import mcp 失败时直接 return，
        --transport stdio 表现为"连上了但永远没有响应"。这里屏蔽 SDK 再走一遍握手。"""
        code = (
            "import sys\n"
            "sys.path.insert(0, r'{scripts}')\n"
            "sys.modules['mcp'] = None\n"
            "import mcp_server\n"
            "mcp_server.run_mcp_stdio()\n"
        ).format(scripts=str(SCRIPTS_DIR))
        reqs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}]
        proc = subprocess.run([sys.executable, "-c", code],
                              input="\n".join(json.dumps(x) for x in reqs) + "\n",
                              capture_output=True, text=True, timeout=120,
                              cwd=str(BASE_DIR))
        assert proc.returncode == 0, proc.stderr[-800:]
        frames = [json.loads(ln) for ln in proc.stdout.splitlines() if ln.strip()]
        assert [f["id"] for f in frames] == [1, 2]
        assert len(frames[1]["result"]["tools"]) == 14


# ============================================================
# 4. stdout 卫生
# ============================================================
class TestStdoutHygiene:
    def test_registry_warn_goes_to_stderr(self):
        import app_registry
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            app_registry._warn("⚠️ 测试告警")
        assert buf_out.getvalue() == ""
        assert "测试告警" in buf_err.getvalue()

    def test_resolve_unknown_token_does_not_write_stdout(self):
        """注册表解析告警若打到 stdout，stdio 模式下会打崩 JSON-RPC 通道"""
        import app_registry
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
            app_registry.resolve_sources("绝对不存在的源xyz")
            app_registry.resolve_apps("绝对不存在的源xyz")
        assert buf_out.getvalue() == ""
        assert "未识别" in buf_err.getvalue()

    def test_call_tool_redirects_print_noise(self):
        """工具内部若有 print，必须被赶到 stderr，响应仍是干净 dict"""
        import mcp_server
        buf_out, buf_err = io.StringIO(), io.StringIO()
        original = mcp_server.TOOLS_REGISTRY["list_sources"]["func"]

        def chatty(**kw):
            print("我这句不该出现在 stdout")
            return original(**kw)

        mcp_server.TOOLS_REGISTRY["list_sources"]["func"] = chatty
        try:
            with contextlib.redirect_stdout(buf_out), contextlib.redirect_stderr(buf_err):
                r = mcp_server.call_tool("list_sources", {"limit": 1})
        finally:
            mcp_server.TOOLS_REGISTRY["list_sources"]["func"] = original
        assert r["ok"] is True
        assert buf_out.getvalue() == ""
        assert "不该出现在 stdout" in buf_err.getvalue()


# ============================================================
# 5. 计数真源 + 对账闸
# ============================================================
class TestPackageBuildGate:
    """v10.8：对账闸接入打包流程；上一轮 zip 不得混进新一轮"""

    def test_zip_is_excluded_from_collection(self, tmp_path):
        import package_build as pb
        root = tmp_path / "pkg"
        (root / "scripts").mkdir(parents=True)
        (root / "SKILL.md").write_text("x", encoding="utf-8")
        (root / "scripts" / "run.py").write_text("x", encoding="utf-8")
        (root / "pkg.zip").write_bytes(b"PK\x03\x04" + b"0" * 100)   # 上一轮产物

        n, size, files = pb.collect_files(root)
        assert n == 2 and size == 2
        assert not any(f.suffix == ".zip" for f in files)

    def test_pycache_and_data_still_excluded(self, tmp_path):
        import package_build as pb
        root = tmp_path / "pkg2"
        (root / "__pycache__").mkdir(parents=True)
        (root / "data").mkdir()
        (root / "scripts").mkdir()
        (root / "scripts" / "a.py").write_text("x", encoding="utf-8")
        (root / "__pycache__" / "a.pyc").write_bytes(b"\x00")
        (root / "data" / "monitor.db").write_bytes(b"sqlite")
        n, _, files = pb.collect_files(root)
        assert n == 1 and files[0].name == "a.py"

    def test_selfcheck_runs_inside_build(self):
        import package_build as pb
        assert callable(pb.run_selfcheck)
        assert pb.run_selfcheck(BASE_DIR) == []          # 当前仓库必须全绿

    def test_selfcheck_failure_blocks_build(self, monkeypatch, tmp_path):
        """对账闸红的时候 package_build 必须非零退出，不能只打印警告"""
        import package_build as pb
        fake_root = tmp_path / "notapak"
        (fake_root / "scripts").mkdir(parents=True)
        monkeypatch.setattr(pb, "run_selfcheck",
                            lambda root: [type("C", (), {"name": "假检查", "detail": "漂移"})()])
        monkeypatch.setattr(sys, "argv", ["package_build.py"])
        with pytest.raises(SystemExit) as exc:
            pb.main()
        assert exc.value.code == 1

    def test_skip_selfcheck_flag_exists(self):
        """应急出口要有，但默认必须开闸"""
        import package_build as pb
        src = (SCRIPTS_DIR / "package_build.py").read_text(encoding="utf-8")
        assert "--skip-selfcheck" in src
        assert "args.skip_selfcheck" in src
        assert "if not args.skip_selfcheck" in src

    def test_artifact_zip_lands_outside_source_tree(self, tmp_path):
        """回归：zip 写到包根会被 selfcheck 的交付卫生判成"包内有二进制"，
        于是每打一次包下一次就对账必红"""
        import package_build as pb
        src = (SCRIPTS_DIR / "package_build.py").read_text(encoding="utf-8")
        assert "root.parent" in src
        assert "--out" in src
        assert 'zip_path = root / ' not in src

        root = tmp_path / "skill"
        (root / "scripts").mkdir(parents=True)
        (root / "SKILL.md").write_text("x", encoding="utf-8")
        out = root.parent / f"{root.name}.zip"
        pb.build_zip(root, list(root.rglob("*")), out)
        assert out.exists() and out.parent == root.parent
        not_in_tree = [p for p in root.rglob("*.zip")]
        assert not_in_tree == []

    def test_build_then_selfcheck_still_green(self):
        """打完包立刻跑对闸，必须仍然全绿（两工具不能互相打架）"""
        zip_in_tree = list(BASE_DIR.rglob("*.zip"))
        assert zip_in_tree == [], f"源码树里躺着打包产物: {zip_in_tree}"
        import selfcheck
        assert [c.name for c in selfcheck.check_all() if not c.ok] == []


class TestVersionMarkers:
    def test_health_endpoint_uses_constant(self):
        """回归：/health 曾硬编码 "app-home-monitor mcp v10.7"，版本 bump 时不跟着变"""
        src = (SCRIPTS_DIR / "mcp_server.py").read_text(encoding="utf-8")
        assert '"app-home-monitor mcp v' not in src
        assert '"server": SERVER_NAME' in src

    def test_health_endpoint_reports_current_version(self):
        """真起 HTTP 服务问 /health，别只读源码字符串（MCPHandler 是函数内类，只能这么起）"""
        import socket
        import threading
        import time
        import urllib.request
        import mcp_server

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        threading.Thread(target=mcp_server.run_http_server,
                         args=("127.0.0.1", port), daemon=True).start()
        time.sleep(0.8)

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            body = json.loads(resp.read())
        assert body["ok"] is True
        assert body["version"] == mcp_server.SERVER_VERSION
        assert body["server"] == mcp_server.SERVER_NAME
        assert body["tools"] == len(mcp_server.TOOLS_REGISTRY) == 14


# ============================================================
# 6. 依赖清单真源
# ============================================================
class TestDepsTruth:
    def test_bs4_lxml_not_required(self):
        """全代码库没有一处 import bs4/lxml，不能挂在必需依赖上骗 pip"""
        from deps import ALL_DEPS, REQUIRED_DEPS
        for ghost in ("bs4", "beautifulsoup4", "lxml"):
            assert ghost not in REQUIRED_DEPS
            assert ghost not in ALL_DEPS

    def test_croniter_is_optional(self):
        from deps import OPTIONAL_DEPS, REQUIRED_DEPS
        assert "croniter" not in REQUIRED_DEPS
        assert "croniter" in OPTIONAL_DEPS

    def test_numpy_and_mcp_declared(self):
        from deps import ALL_DEPS
        assert "numpy" in ALL_DEPS and "mcp" in ALL_DEPS


class TestSourceStats:
    def test_counts_sum_to_total(self):
        import app_registry as ar
        st = ar.source_stats()
        assert sum(st["by_source_type"].values()) == st["total"]
        assert sum(st["by_category"].values()) == st["total"]
        assert sum(st["by_scrapable"].values()) == st["total"]
        assert st["scrapable_count"] == st["total"] - st["by_scrapable"].get("none", 0)

    def test_headline_matches_registry(self):
        import app_registry as ar
        st = ar.source_stats()
        assert st["headline"].startswith(str(st["total"]))
        assert str(st["app_count"]) in st["headline"]

    def test_searchable_count_matches_registry(self):
        import app_registry as ar
        truth = sum(1 for c in ar.all_configs().values()
                    if c.search_url and c.search_url.strip())
        assert ar.source_stats()["searchable_count"] == truth

    def test_section_count_is_derived_not_magic(self):
        import word_exporter as we
        src = (SCRIPTS_DIR / "word_exporter.py").read_text(encoding="utf-8")
        assert we.SECTION_COUNT == len(we.TOP_LEVEL_SECTIONS) == 14
        for title in we.TOP_LEVEL_SECTIONS:
            assert f'"{title}' in src, f"板块 {title} 在导出代码里找不到"


class TestSelfCheck:
    def test_all_checks_pass(self):
        import selfcheck
        checks = selfcheck.check_all()
        failed = [c.name + ": " + c.detail for c in checks if not c.ok]
        assert not failed, "对账闸未全绿:\n" + "\n".join(failed)

    def test_check_count(self):
        import selfcheck
        assert len(selfcheck.check_all()) == 9

    def test_cli_exit_code_zero(self):
        proc = subprocess.run([sys.executable, str(SCRIPTS_DIR / "selfcheck.py"), "--json"],
                              capture_output=True, text=True, timeout=180, cwd=str(BASE_DIR))
        assert proc.returncode == 0, proc.stdout[-1500:] + proc.stderr[-1500:]
        data = json.loads(proc.stdout)
        assert len(data) == 9 and all(x["ok"] for x in data)

    def test_wrong_number_in_doc_is_caught(self, monkeypatch):
        """闸必须能变红：把文档里的源数改成错的，check_source_counts 要 FAIL"""
        import selfcheck
        import app_registry as ar
        truth = ar.source_stats()["total"]

        real = selfcheck._read
        doc = real(selfcheck.SKILL_MD).replace(f"{truth} 个数据源", "999 个数据源")
        assert "999 个数据源" in doc          # 确保真的改到了
        monkeypatch.setattr(selfcheck, "_read",
                            lambda p: doc if p == selfcheck.SKILL_MD else real(p))
        c = selfcheck.check_source_counts()
        assert c.ok is False and "999" in c.detail

    def test_stale_tool_count_is_caught(self, monkeypatch):
        import selfcheck
        real = selfcheck._read

        def fake(p):
            if p == selfcheck.SKILL_MD:
                return real(p).replace("14 个工具", "20 个工具")
            return real(p)

        monkeypatch.setattr(selfcheck, "_read", fake)
        assert selfcheck.check_mcp_tools().ok is False

    def test_unparseable_requirement_is_caught(self, monkeypatch):
        """v10.7 事故复盘：requirements.txt 结尾混进了工具残留标签"""
        import selfcheck
        real = selfcheck._read

        def fake(p):
            if p == selfcheck.REQUIREMENTS:
                return real(p) + "\n</content>\n"
            return real(p)

        monkeypatch.setattr(selfcheck, "_read", fake)
        c = selfcheck.check_requirements()
        assert c.ok is False and "</content>" in c.detail

    def test_hygiene_catches_pycache(self, tmp_path, monkeypatch):
        import selfcheck
        cache = selfcheck.BASE_DIR / "__pycache__"
        made_here = False
        if not cache.exists():
            cache.mkdir()
            made_here = True
        try:
            (cache / "x.pyc").write_bytes(b"\x00")
            assert selfcheck.check_hygiene().ok is False
        finally:
            (cache / "x.pyc").unlink(missing_ok=True)
            if made_here:
                cache.rmdir()

    def test_requirements_is_pip_installable(self):
        """真跑一次 pip 解析（--dry-run 不下载），防止再出现破损行"""
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "--dry-run", "--no-deps",
             "-r", str(SCRIPTS_DIR / "requirements.txt")],
            capture_output=True, text=True, timeout=300)
        blob = proc.stdout + proc.stderr
        assert "Invalid requirement" not in blob, blob[-800:]
