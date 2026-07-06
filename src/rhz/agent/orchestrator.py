"""Main trading agent orchestrator."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import structlog

from rhz.agent.llm import create_llm
from rhz.agent.prompts import CYCLE_PROMPT_TEMPLATE, SYSTEM_PROMPT
from rhz.config import AppConfig
from rhz.mcp.client import RobinhoodMCPClient
from rhz.risk.manager import RiskManager
from rhz.strategy.engine import StrategyEngine
from rhz.tracking.journal import TradeJournal
from rhz.tracking.performance import PerformanceTracker

log = structlog.get_logger(__name__)


class TradingAgent:
    """Orchestrates a full trading cycle: analyze → risk-check → execute → track."""

    def __init__(self, config: AppConfig):
        self.config = config
        self.client = RobinhoodMCPClient(config)
        self.strategy_engine = StrategyEngine(config, self.client)
        self.risk_manager = RiskManager(config)
        self.performance = PerformanceTracker(config, self.client)
        self.journal = TradeJournal(config)
        self.llm = create_llm(config.agent)

    async def run_cycle(self) -> dict:
        """Execute one complete trading cycle."""
        log.info("cycle_start", dry_run=self.config.execution.dry_run)
        result: dict = {"timestamp": datetime.now(UTC).isoformat(), "actions": []}

        # 1. Fetch portfolio state
        portfolio_data = await self.client.get_portfolio()
        positions_data = await self.client.get_equity_positions()
        state = self.risk_manager.parse_portfolio(
            portfolio_data if isinstance(portfolio_data, dict) else {},
            positions_data,
        )

        # 2. Record performance vs SPY
        perf_snapshot = await self.performance.record(
            portfolio_data if isinstance(portfolio_data, dict) else {},
            len(state.positions),
            state.cash_pct,
        )
        result["performance"] = {
            "alpha_pct": perf_snapshot.alpha_pct,
            "portfolio_return_pct": perf_snapshot.portfolio_return_pct,
            "benchmark_return_pct": perf_snapshot.benchmark_return_pct,
        }

        # 3. Run strategy engine
        signals = await self.strategy_engine.run()
        result["signals"] = [
            {"symbol": s.symbol, "action": s.action.value, "conviction": s.conviction}
            for s in signals
        ]

        # 4. Risk-check and size orders
        snapshot = await self.strategy_engine.build_snapshot()
        orders = self.risk_manager.validate_orders(signals, state, snapshot.quotes)
        result["orders_proposed"] = len(orders)

        # 5. Execute orders (with review step)
        executed = await self._execute_orders(orders)
        result["orders_executed"] = executed

        # 6. LLM summary
        summary = await self._llm_summary(state, signals, orders, perf_snapshot)
        result["agent_summary"] = summary

        log.info("cycle_complete", orders_executed=executed, alpha=perf_snapshot.alpha_pct)
        return result

    async def _execute_orders(self, orders: list) -> int:
        executed = 0
        dry_run = self.config.execution.dry_run

        for order in orders:
            order_payload = _build_order_payload(order)

            review_result = None
            if self.config.execution.require_order_review:
                try:
                    review_result = await self.client.review_equity_order(order_payload)
                    log.info("order_reviewed", symbol=order.symbol, result=review_result)
                except Exception as e:
                    log.error("order_review_failed", symbol=order.symbol, error=str(e))
                    self.journal.record(order, dry_run, status="review_failed")
                    continue

            if dry_run:
                self.journal.record(order, dry_run=True, review_result=review_result, status="dry_run")
                log.info("dry_run_order", symbol=order.symbol, payload=order_payload)
                executed += 1
                continue

            try:
                order_result = await self.client.place_equity_order(order_payload)
                self.journal.record(
                    order, dry_run=False, review_result=review_result,
                    order_result=order_result if isinstance(order_result, dict) else {"raw": order_result},
                    status="placed",
                )
                log.info("order_placed", symbol=order.symbol, result=order_result)
                executed += 1
            except Exception as e:
                log.error("order_failed", symbol=order.symbol, error=str(e))
                self.journal.record(order, dry_run=False, review_result=review_result, status="failed")

        return executed

    async def _llm_summary(self, state, signals, orders, perf) -> str:
        perf_summary = (
            f"Alpha: {perf.alpha_pct:+.2f}% | "
            f"Portfolio: {perf.portfolio_return_pct:+.2f}% | "
            f"SPY: {perf.benchmark_return_pct:+.2f}%"
        )
        portfolio_summary = (
            f"Value: ${state.total_value:,.2f} | "
            f"Buying power: ${state.buying_power:,.2f} | "
            f"Positions: {len(state.positions)} | "
            f"Cash: {state.cash_pct:.1f}%"
        )
        signals_summary = "\n".join(
            f"- {s.symbol} {s.action.value} (conviction {s.conviction:.0f}): {s.rationale[:80]}"
            for s in signals[:10]
        ) or "No signals above conviction threshold"
        orders_summary = "\n".join(
            f"- {o.side.upper()} {o.symbol}: "
            f"${o.dollar_amount or 0:.2f}" if o.dollar_amount else
            f"- {o.side.upper()} {o.symbol}: {o.quantity} shares — {o.rationale[:60]}"
            for o in orders
        ) or "No orders proposed"

        prompt = CYCLE_PROMPT_TEMPLATE.format(
            timestamp=datetime.now(UTC).isoformat(),
            performance_summary=perf_summary,
            portfolio_summary=portfolio_summary,
            signals_summary=signals_summary,
            orders_summary=orders_summary,
            dry_run=self.config.execution.dry_run,
            max_position_pct=self.config.risk.max_position_pct,
            max_daily_loss_pct=self.config.risk.max_daily_loss_pct,
            min_conviction=self.config.strategy.min_conviction_score,
        )

        try:
            response = await self.llm.chat(
                SYSTEM_PROMPT,
                [{"role": "user", "content": prompt}],
            )
            return response.get("content", "")
        except Exception as e:
            log.error("llm_summary_failed", error=str(e))
            return f"LLM summary unavailable: {e}"


def _build_order_payload(order) -> dict:
    payload: dict = {
        "symbol": order.symbol,
        "side": order.side,
        "type": order.order_type,
        "time_in_force": order.time_in_force,
    }
    if order.quantity is not None:
        payload["quantity"] = order.quantity
    if order.dollar_amount is not None:
        payload["amount"] = order.dollar_amount
    return payload
