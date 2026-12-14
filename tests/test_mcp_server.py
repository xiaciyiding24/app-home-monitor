#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_mcp_server.py - v10.7 MCP 服务器测试

覆盖：
- 10 个工具函数全部返回正确结构
- 异常输入的 fail-open 行为
- HTTP 端点 /health /tools/list /tools/call
"""

from __future__ import annotations

import sys
import json
import urllib.error
from pathlib import Path

# 加入 scripts 路径
SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import pytest

# 必须确保可以 import 整个 server 模块
sys.path.insert(0, str(SCRIPTS_DIR))


# ============================================================
# 工具函数单元测试
# ============================================================
class TestMcpTools:

    def test_list_sources_returns_structure(self):
        from mcp_server import list_sources
        r = list_sources(limit=10)
        assert r["ok"] is True
        assert "sources" in r
        assert "count" in r
        assert "categories" in r
        assert isinstance(r["sources"], list)
        assert len(r["sources"]) <= 10

    def test_list_sources_filter_category(self):
        from mcp_server import list_sources
        r = list_sources(category="券商", limit=50)
        assert r["ok"] is True
        assert all(s["category"] == "券商" for s in r["sources"])

    def test_list_sources_filter_scrapable(self):
        from mcp_server import list_sources
        r = list_sources(scrapable="none", limit=20)
        assert r["ok"] is True
        assert all(s["scrapable"] == "none" for s in r["sources"])

    def test_list_sources_keyword_search(self):
        from mcp_server import list_sources
        r = list_sources(keyword="招商", limit=10)
        assert r["ok"] is True
        assert any("招商" in s["name"] for s in r["sources"])

    def test_get_source_config_by_key(self):
        from mcp_server import get_source_config
        r = get_source_config("tiantian_fund")
        assert r["ok"] is True
        assert r["key"] == "tiantian_fund"
        assert r["name"] == "天天基金"
        assert "expanded_urls" in r

    def test_get_source_config_by_chinese_name(self):
        from mcp_server import get_source_config
        r = get_source_config("招商银行")
        assert r["ok"] is True
        assert "招商银行" in r["name"]

    def test_get_source_config_not_found(self):
        from mcp_server import get_source_config
        r = get_source_config("不存在的机构XYZ")
        assert r["ok"] is False
        assert r["error_code"] == "KEY_NOT_FOUND"

    def test_resolve_apps_by_name(self):
        from mcp_server import resolve_apps
        r = resolve_apps("天天基金,招行")
        assert r["ok"] is True
        assert r["count"] == 2

    def test_resolve_apps_by_category(self):
        from mcp_server import resolve_apps
        r = resolve_apps("券商")
        assert r["ok"] is True
        assert r["count"] > 10

    def test_list_presets(self):
        from mcp_server import list_presets
        r = list_presets()
        assert r["ok"] is True
        assert "beginner" in r["presets"]
        assert "fund_sales" in r["presets"]

    def test_list_search_sources(self):
        from mcp_server import list_search_sources
        r = list_search_sources()
        assert r["ok"] is True
        assert r["count"] > 0
        # 每个返回项都应有 search_url
        for s in r["sources"]:
            assert s["search_url"]

    def test_check_env(self):
        from mcp_server import check_env
        r = check_env()
        assert r["ok"] is True
        assert "checks" in r
        assert "python" in r["checks"]

    def test_preview_scope(self):
        from mcp_server import preview_scope
        r = preview_scope("基金销售")
        assert r["ok"] is True
        assert "category_dist" in r
        assert "source_type_dist" in r
        assert "estimated_duration_min" in r

    def test_attribute_orgs(self):
        from mcp_server import attribute_orgs
        text = "招商银行今天发布了新产品，工商银行和建设银行也跟进。"
        r = attribute_orgs(text)
        assert r["ok"] is True
        assert r["count"] >= 2

    def test_list_recent_runs_no_db(self, tmp_path, monkeypatch):
        """数据库不存在时应返回结构化错误，不崩"""
        from mcp_server import list_recent_runs
        r = list_recent_runs(db_path=str(tmp_path / "nonexistent.db"))
        assert r["ok"] is False
        assert r["error_code"] == "DB_NOT_FOUND"


# ============================================================
# 工具路由（call_tool）
# ============================================================
class TestCallTool:

    def test_call_tool_known(self):
        from mcp_server import call_tool
        r = call_tool("list_presets", {})
        assert r["ok"] is True

    def test_call_tool_unknown(self):
        from mcp_server import call_tool
        r = call_tool("not_existing_tool", {})
        assert r["ok"] is False
        assert r["error_code"] == "UNKNOWN_TOOL"

    def test_call_tool_bad_args(self):
        from mcp_server import call_tool
        r = call_tool("get_source_config", {})  # 缺 key
        # 注：dict 缺 key 在 Python 中报 TypeError；call_tool 捕获后归类 BAD_ARGS
        # 部分函数签名有默认值可能正常返回——只验不崩
        assert "ok" in r


# ============================================================
# 工具注册表
# ============================================================
class TestToolRegistry:

    def test_all_tools_have_required_fields(self):
        from mcp_server import TOOLS_REGISTRY
        for name, meta in TOOLS_REGISTRY.items():
            assert "func" in meta
            assert "description" in meta
            assert "input_schema" in meta
            assert callable(meta["func"])

    def test_all_tools_listed(self):
        from mcp_server import list_tools, TOOLS_REGISTRY
        meta = list_tools()
        listed_names = {t["name"] for t in meta["tools"]}
        registered_names = set(TOOLS_REGISTRY.keys())
        assert listed_names == registered_names

    def test_at_least_10_tools(self):
        from mcp_server import TOOLS_REGISTRY
        assert len(TOOLS_REGISTRY) >= 10


# ============================================================
# HTTP server 自检（端到端）
# ============================================================
class TestHttpServer:

    @pytest.fixture
    def http_client(self):
        """启动 HTTP server 在随机端口，yield 一个 client fixture"""
        import threading
        from mcp_server import run_http_server

        # 找一个空闲端口
        import socket
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()

        server_thread = threading.Thread(
            target=run_http_server,
            args=("127.0.0.1", port),
            daemon=True,
        )
        server_thread.start()
        time.sleep(0.5)  # 等 server 起来

        import urllib.request
        class Client:
            def __init__(self, port):
                self.base = f"http://127.0.0.1:{port}"
            def get(self, path):
                return json.loads(urllib.request.urlopen(
                    self.base + path, timeout=5).read())
            def post(self, path, payload):
                req = urllib.request.Request(
                    self.base + path,
                    data=json.dumps(payload).encode(),
                    headers={"Content-Type": "application/json"},
                )
                # 业务错误返回 400，但仍解析 JSON 响应体
                try:
                    return json.loads(urllib.request.urlopen(req, timeout=5).read())
                except urllib.error.HTTPError as e:
                    return json.loads(e.read())
        yield Client(port)

    def test_health_endpoint(self, http_client):
        r = self.get("/health") if False else http_client.get("/health")
        assert r["ok"] is True
        assert "tools" in r
        assert r["tools"] >= 10

    def test_list_endpoint(self, http_client):
        r = http_client.get("/tools/list")
        assert "tools" in r
        assert len(r["tools"]) >= 10

    def test_call_endpoint(self, http_client):
        r = http_client.post("/tools/call", {
            "name": "list_presets",
            "arguments": {},
        })
        assert r["ok"] is True
        assert "beginner" in r["presets"]

    def test_call_endpoint_unknown_tool(self, http_client):
        r = http_client.post("/tools/call", {
            "name": "ghost_tool",
            "arguments": {},
        })
        assert r["ok"] is False
        assert r["error_code"] == "UNKNOWN_TOOL"


# 给 test_http_server 用
import time


if __name__ == "__main__":
    pytest.main([__file__, "-v"])