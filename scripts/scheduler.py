# -*- coding: utf-8 -*-
"""
scheduler.py - 定时任务调度（真 cron + 指数退避 + 健康探活）

修复 FIX-3：原 `time.sleep(30)` 阻塞循环被替换为：
1. 基于 croniter 的精确下次执行时间
2. 失败时指数退避（1min, 2min, 4min, 8min, ... 上限 60min）
3. health.json 探活文件：最近状态 + 时间戳
4. KeyboardInterrupt 优雅退出
5. 死信保护：连续失败 10 次强制停服告警

用法（通过 run.py）：
  python run.py --schedule "0 9 * * 1" --apps all
  python run.py --schedule "*/30 * * * *" --apps 天天基金,京东金融
"""

from __future__ import annotations
import os
import sys
import time
import json
import threading
from datetime import datetime
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
BASE_DIR = SCRIPTS_DIR.parent
DATA_DIR = BASE_DIR / "data"
SCHEDULER_LOG_DIR = DATA_DIR / "scheduler_logs"
HEALTH_FILE = SCHEDULER_LOG_DIR / "health.json"

sys.path.insert(0, str(SCRIPTS_DIR))

# 指数退避参数
INITIAL_BACKOFF = 60          # 首次失败退避 60s
MAX_BACKOFF = 3600            # 上限 60 分钟
BACKOFF_MULTIPLIER = 2        # 指数倍数
MAX_CONSECUTIVE_FAILURES = 10  # 连续失败上限


class Scheduler:
    """基于 croniter 的真 cron 调度器"""

    def __init__(self, cron_expr: str, apps_spec: str, headless: bool = True,
                 output_prefix: str = "定时报告", run_options: dict = None):
        self.cron_expr = cron_expr
        self.apps_spec = apps_spec
        self.headless = headless
        self.output_prefix = output_prefix
        # v10.3: 透传给 run_scrape_and_export 的附加参数
        # （proxy / with_vision / with_llm_comment / with_llm_analysis / with_video）
        self.run_options = dict(run_options or {})
        self.consecutive_failures = 0
        self.current_backoff = 0
        self._stop_event = threading.Event()
        SCHEDULER_LOG_DIR.mkdir(parents=True, exist_ok=True)

    def stop(self):
        self._stop_event.set()

    def _log(self, msg: str):
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {msg}"
        print(line, flush=True)
        try:
            log_file = SCHEDULER_LOG_DIR / "schedule.log"
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def _write_health(self, status: str, last_run_ts: str = "", next_run_ts: str = ""):
        """写健康探活文件"""
        try:
            health = {
                "status": status,
                "last_run_ts": last_run_ts,
                "next_run_ts": next_run_ts,
                "consecutive_failures": self.consecutive_failures,
                "cron": self.cron_expr,
                "apps": self.apps_spec,
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            }
            # 用 SCHEDULER_LOG_DIR 动态计算（允许测试时改路径）
            health_path = SCHEDULER_LOG_DIR / "health.json"
            with open(health_path, "w", encoding="utf-8") as f:
                json.dump(health, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _next_run(self, base_time: datetime) -> datetime:
        """计算下次执行时间（不基于当前时间，避免漂移）

        v10.8：优先用 croniter（支持 L/W/# 等扩展语法），未安装时退回
        cron_fallback 的纯标准库实现，覆盖常用五段子集。
        """
        try:
            from croniter import croniter
        except ImportError:
            from cron_fallback import next_run
            return next_run(self.cron_expr, base_time)
        cron = croniter(self.cron_expr, base_time)
        return cron.get_next(datetime)

    def _run_once(self) -> bool:
        """执行一次爬取；返回 True=成功, False=失败"""
        try:
            from run import run_scrape_and_export
            output_name = f"{self.output_prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            self._log(f"⏰ 开始爬取: {self.apps_spec}")
            # v10.3: 透传 CLI 附加参数（此前 --schedule 路径静默丢弃 proxy/with-vision 等）
            run_scrape_and_export(self.apps_spec, headless=self.headless,
                                  output_name=output_name, **self.run_options)
            self._log("✅ 爬取完成")
            return True
        except Exception as e:
            self._log(f"❌ 爬取失败: {e}")
            return False

    def _wait_until(self, target: datetime):
        """智能等待到 target 时间，每 30s 检查一次 stop 标志"""
        while not self._stop_event.is_set():
            now = datetime.now()
            remaining = (target - now).total_seconds()
            if remaining <= 0:
                return
            sleep_for = min(30, remaining)
            try:
                self._stop_event.wait(timeout=sleep_for)
            except Exception:
                time.sleep(sleep_for)

    def run(self):
        """主循环（阻塞）"""
        # v10.8：croniter 不再是硬依赖。装了就用它（语法更全），
        # 没装则校验纯标准库兜底解析器能否吃下这个表达式。
        try:
            import croniter  # noqa: F401
            engine = "croniter"
        except ImportError:
            engine = "stdlib"
        if engine == "stdlib":
            from cron_fallback import CronExprError, parse_cron
            try:
                parse_cron(self.cron_expr)
            except CronExprError as e:
                self._log(f"❌ cron 表达式不可用（未装 croniter，兜底解析器不认）: {e}")
                self._write_health("config_error")
                return

        self._log("=" * 60)
        self._log("定时任务已启动（真 cron + 指数退避）")
        self._log(f"  cron表达式: {self.cron_expr}")
        self._log(f"  爬取范围: {self.apps_spec}")
        self._log(f"  无头模式: {self.headless}")
        self._log("  按 Ctrl+C 停止")
        self._log("=" * 60)

        # 首次执行时间 = 下次 cron 触发时间（不立即跑）
        next_run = self._next_run(datetime.now())
        self._log(f"  下次运行: {next_run}")
        self._write_health("ok", next_run_ts=next_run.isoformat(timespec="seconds"))

        try:
            while not self._stop_event.is_set():
                now = datetime.now()
                if now >= next_run:
                    # 应用退避
                    if self.current_backoff > 0:
                        self._log(f"  退避中，等待 {self.current_backoff}s 后重试...")
                        self._wait_until(datetime.fromtimestamp(now.timestamp() + self.current_backoff))
                        if self._stop_event.is_set():
                            break

                    # 死信保护
                    if self.consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                        self._log(f"❌ 连续失败 {self.consecutive_failures} 次，自动停服")
                        self._write_health("dead_letter",
                                           last_run_ts=now.isoformat(timespec="seconds"))
                        break

                    # 执行
                    success = self._run_once()
                    last_run_ts = datetime.now().isoformat(timespec="seconds")
                    if success:
                        self.consecutive_failures = 0
                        self.current_backoff = 0
                        self._write_health("ok", last_run_ts=last_run_ts)
                    else:
                        self.consecutive_failures += 1
                        self.current_backoff = min(
                            INITIAL_BACKOFF * (BACKOFF_MULTIPLIER ** (self.consecutive_failures - 1)),
                            MAX_BACKOFF,
                        )
                        self._write_health("failed", last_run_ts=last_run_ts)

                    # 计算下次执行时间
                    # v10.3 修复: 基于本轮原触发时间计算（而非 datetime.now()）——
                    # 高频 cron（如 */30）任务跨窗口结束时，now() 会跳过未执行的窗口
                    next_run = self._next_run(next_run)
                    self._log(f"  下次运行: {next_run}")
                    self._write_health("ok" if success else "failed",
                                       last_run_ts=last_run_ts,
                                       next_run_ts=next_run.isoformat(timespec="seconds"))
                else:
                    # 智能等待
                    self._wait_until(next_run)

            self._log("🛑 定时任务已停止")
            self._write_health("stopped")
        except KeyboardInterrupt:
            self._log("🛑 收到中断信号，停止中...")
            self._write_health("interrupted")


# ============================================================
# 兼容旧 API
# ============================================================
def run_scheduled(cron_expr: str, apps_spec: str = "all", headless: bool = True,
                  run_options: dict = None):
    """启动定时任务（阻塞运行）— 向后兼容旧 API

    v10.3: 新增 run_options 透传 proxy / with_vision 等附加参数。
    """
    sched = Scheduler(cron_expr, apps_spec, headless, run_options=run_options)
    sched.run()


def run_scheduled_background(cron_expr: str, apps_spec: str = "all", headless: bool = True,
                             run_options: dict = None) -> threading.Thread:
    """后台线程运行定时任务（非阻塞）"""
    sched = Scheduler(cron_expr, apps_spec, headless, run_options=run_options)
    t = threading.Thread(target=sched.run, daemon=True)
    t.start()
    return t


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="定时爬取调度器")
    parser.add_argument("--cron", type=str, required=True, help="cron表达式")
    parser.add_argument("--apps", type=str, default="all", help="爬取范围")
    parser.add_argument("--no-headless", action="store_true", help="有头模式")
    args = parser.parse_args()
    run_scheduled(args.cron, args.apps, not args.no_headless)
