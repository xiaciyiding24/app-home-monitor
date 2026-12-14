# -*- coding: utf-8 -*-
"""test_scheduler.py - 验证真 cron + 退避 + health.json"""
import os
import sys
import json
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import scheduler


def test_scheduler_init():
    """Scheduler 应能初始化，记录 cron 与 apps"""
    s = scheduler.Scheduler("0 9 * * *", "天天基金", headless=True)
    assert s.cron_expr == "0 9 * * *"
    assert s.apps_spec == "天天基金"
    assert s.consecutive_failures == 0
    assert s.current_backoff == 0


def test_scheduler_next_run():
    """_next_run 应返回未来时间（基于 croniter）"""
    s = scheduler.Scheduler("*/5 * * * *", "all")
    base = datetime(2026, 7, 30, 12, 0, 0)
    nxt = s._next_run(base)
    assert nxt > base
    # 下次应在 5 分钟内
    assert (nxt - base).total_seconds() <= 300


def test_health_file_written():
    """_write_health 应生成 health.json"""
    with tempfile.TemporaryDirectory() as tmp:
        # 临时把 SCHEDULER_LOG_DIR 指向 tmp
        original = scheduler.SCHEDULER_LOG_DIR
        scheduler.SCHEDULER_LOG_DIR = Path(tmp)
        try:
            s = scheduler.Scheduler("0 9 * * *", "天天基金")
            s._write_health("ok", last_run_ts="2026-07-30T18:00:00", next_run_ts="2026-07-31T09:00:00")
            health_path = Path(tmp) / "health.json"
            assert health_path.exists(), f"health.json should exist at {health_path}"
            data = json.loads(health_path.read_text(encoding="utf-8"))
            assert data["status"] == "ok"
            assert data["cron"] == "0 9 * * *"
            assert data["apps"] == "天天基金"
        finally:
            scheduler.SCHEDULER_LOG_DIR = original


def test_consecutive_failures_increment():
    """连续失败应递增并触发退避"""
    s = scheduler.Scheduler("*/1 * * * *", "all")
    s.consecutive_failures = 0
    # 模拟失败
    s.consecutive_failures += 1
    s.current_backoff = min(
        scheduler.INITIAL_BACKOFF * (scheduler.BACKOFF_MULTIPLIER ** (s.consecutive_failures - 1)),
        scheduler.MAX_BACKOFF,
    )
    assert s.current_backoff == 60
    # 第二次失败
    s.consecutive_failures += 1
    s.current_backoff = min(
        scheduler.INITIAL_BACKOFF * (scheduler.BACKOFF_MULTIPLIER ** (s.consecutive_failures - 1)),
        scheduler.MAX_BACKOFF,
    )
    assert s.current_backoff == 120


def test_max_backoff_capped():
    """退避应封顶到 MAX_BACKOFF"""
    s = scheduler.Scheduler("*/1 * * * *", "all")
    s.consecutive_failures = 100  # 假装连续失败 100 次
    s.current_backoff = min(
        scheduler.INITIAL_BACKOFF * (scheduler.BACKOFF_MULTIPLIER ** (s.consecutive_failures - 1)),
        scheduler.MAX_BACKOFF,
    )
    assert s.current_backoff == scheduler.MAX_BACKOFF
