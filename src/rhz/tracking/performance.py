"""Performance tracking and SPY benchmark comparison."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import structlog

from rhz.config import AppConfig, data_dir
from rhz.mcp.client import RobinhoodMCPClient

log = structlog.get_logger(__name__)


@dataclass
class PerformanceSnapshot:
    timestamp: str
    portfolio_value: float
    benchmark_value: float
    portfolio_return_pct: float
    benchmark_return_pct: float
    alpha_pct: float  # portfolio return - benchmark return
    positions_count: int
    cash_pct: float


@dataclass
class PerformanceReport:
    windows: dict[str, dict]
    latest: PerformanceSnapshot | None
    beating_benchmark: bool


class PerformanceTracker:
    """Track portfolio performance vs S&P 500 (SPY) benchmark."""

    def __init__(self, config: AppConfig, client: RobinhoodMCPClient):
        self.config = config
        self.client = client
        self.data_path = data_dir(config) / "performance.jsonl"
        self.baseline_path = data_dir(config) / "baseline.json"

    def _load_history(self) -> list[dict]:
        if not self.data_path.exists():
            return []
        records = []
        for line in self.data_path.read_text().strip().split("\n"):
            if line:
                records.append(json.loads(line))
        return records

    def _save_snapshot(self, snapshot: PerformanceSnapshot) -> None:
        with self.data_path.open("a") as f:
            f.write(json.dumps(asdict(snapshot)) + "\n")

    def _ensure_baseline(self, portfolio_value: float, benchmark_price: float) -> dict:
        if self.baseline_path.exists():
            return json.loads(self.baseline_path.read_text())

        baseline = {
            "started_at": datetime.now(UTC).isoformat(),
            "initial_portfolio_value": portfolio_value,
            "initial_benchmark_price": benchmark_price,
        }
        self.baseline_path.write_text(json.dumps(baseline, indent=2))
        return baseline

    async def record(self, portfolio_data: dict, positions_count: int, cash_pct: float) -> PerformanceSnapshot:
        benchmark = self.config.strategy.benchmark_symbol
        portfolio_value = float(
            portfolio_data.get("equity") or portfolio_data.get("total_value") or 0
        )

        bench_quotes = await self.client.get_equity_quotes([benchmark])
        bench_price = _extract_price(bench_quotes, benchmark) or 0

        baseline = self._ensure_baseline(portfolio_value, bench_price)
        init_portfolio = baseline["initial_portfolio_value"]
        init_bench = baseline["initial_benchmark_price"]

        port_return = ((portfolio_value - init_portfolio) / init_portfolio * 100) if init_portfolio else 0
        bench_return = ((bench_price - init_bench) / init_bench * 100) if init_bench else 0

        snapshot = PerformanceSnapshot(
            timestamp=datetime.now(UTC).isoformat(),
            portfolio_value=portfolio_value,
            benchmark_value=bench_price,
            portfolio_return_pct=round(port_return, 2),
            benchmark_return_pct=round(bench_return, 2),
            alpha_pct=round(port_return - bench_return, 2),
            positions_count=positions_count,
            cash_pct=round(cash_pct, 2),
        )
        self._save_snapshot(snapshot)
        log.info(
            "performance_recorded",
            alpha=snapshot.alpha_pct,
            portfolio_return=snapshot.portfolio_return_pct,
            benchmark_return=snapshot.benchmark_return_pct,
        )
        return snapshot

    def generate_report(self) -> PerformanceReport:
        history = self._load_history()
        if not history:
            return PerformanceReport(windows={}, latest=None, beating_benchmark=False)

        latest_data = history[-1]
        latest = PerformanceSnapshot(**latest_data)
        windows: dict[str, dict] = {}

        for days in self.config.tracking.performance_windows_days:
            cutoff = datetime.now(UTC) - timedelta(days=days)
            window_records = [
                r for r in history
                if datetime.fromisoformat(r["timestamp"].replace("Z", "+00:00")) >= cutoff
            ]
            if len(window_records) >= 2:
                first = window_records[0]
                last = window_records[-1]
                port_chg = last["portfolio_return_pct"] - first["portfolio_return_pct"]
                bench_chg = last["benchmark_return_pct"] - first["benchmark_return_pct"]
                windows[f"{days}d"] = {
                    "portfolio_return_pct": round(port_chg, 2),
                    "benchmark_return_pct": round(bench_chg, 2),
                    "alpha_pct": round(port_chg - bench_chg, 2),
                    "data_points": len(window_records),
                }

        return PerformanceReport(
            windows=windows,
            latest=latest,
            beating_benchmark=latest.alpha_pct > 0,
        )


def _extract_price(quotes: object, symbol: str) -> float | None:
    if isinstance(quotes, dict):
        if "last_trade_price" in quotes:
            return float(quotes["last_trade_price"])
        results = quotes.get("results") or quotes.get("quotes") or []
        if isinstance(results, list):
            for q in results:
                if isinstance(q, dict) and q.get("symbol") == symbol:
                    return float(q.get("last_trade_price") or q.get("lastTradePrice") or 0)
    return None
