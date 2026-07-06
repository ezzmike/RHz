"""Scheduled runner for autonomous trading cycles."""

from __future__ import annotations

import asyncio
import signal
import sys

import structlog
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from rhz.agent.orchestrator import TradingAgent
from rhz.config import AppConfig, load_config

log = structlog.get_logger(__name__)


def _parse_cron(cron_expr: str) -> dict:
    """Parse a simple cron expression into APScheduler kwargs."""
    parts = cron_expr.split()
    if len(parts) == 5:
        return {
            "minute": parts[0],
            "hour": parts[1],
            "day": parts[2],
            "month": parts[3],
            "day_of_week": parts[4],
        }
    return {"minute": "30", "hour": "10,14", "day_of_week": "mon-fri"}


async def run_once(config: AppConfig | None = None) -> dict:
    cfg = config or load_config()
    agent = TradingAgent(cfg)
    return await agent.run_cycle()


async def run_scheduled(config: AppConfig | None = None) -> None:
    cfg = config or load_config()
    scheduler = AsyncIOScheduler(timezone=cfg.execution.timezone)
    cron_kwargs = _parse_cron(cfg.execution.schedule_cron)

    async def _job():
        try:
            result = await run_once(cfg)
            log.info("scheduled_cycle_done", alpha=result.get("performance", {}).get("alpha_pct"))
        except Exception as e:
            log.error("scheduled_cycle_failed", error=str(e))

    scheduler.add_job(_job, CronTrigger(**cron_kwargs), id="trading_cycle")
    scheduler.start()
    log.info("scheduler_started", cron=cfg.execution.schedule_cron, timezone=cfg.execution.timezone)

    stop_event = asyncio.Event()

    def _shutdown(*_):
        stop_event.set()

    loop = asyncio.get_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _shutdown)

    await stop_event.wait()
    scheduler.shutdown()


def main_scheduled():
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer(),
        ]
    )
    try:
        asyncio.run(run_scheduled())
    except KeyboardInterrupt:
        sys.exit(0)
