"""Risk management — position sizing, limits, and order validation."""

from __future__ import annotations

from dataclasses import dataclass, field

import structlog

from rhz.config import AppConfig, RiskConfig
from rhz.strategy.base import Action, Signal

log = structlog.get_logger(__name__)


@dataclass
class Position:
    symbol: str
    quantity: float
    average_cost: float
    current_price: float
    market_value: float
    unrealized_pnl_pct: float = 0.0


@dataclass
class PortfolioState:
    total_value: float
    buying_power: float
    cash_pct: float
    positions: list[Position] = field(default_factory=list)
    daily_pnl_pct: float = 0.0


@dataclass
class OrderProposal:
    symbol: str
    side: str  # "buy" or "sell"
    quantity: float | None = None
    dollar_amount: float | None = None
    order_type: str = "market"
    time_in_force: str = "gfd"
    signal: Signal | None = None
    rationale: str = ""


@dataclass
class RiskCheckResult:
    approved: bool
    order: OrderProposal | None
    reason: str


class RiskManager:
    """Enforces position limits, stop-losses, and portfolio guardrails."""

    def __init__(self, config: AppConfig):
        self.config = config
        self.risk: RiskConfig = config.risk

    def parse_portfolio(self, portfolio_data: dict, positions_data: dict | list) -> PortfolioState:
        total = _float(portfolio_data.get("equity") or portfolio_data.get("total_value")) or 0
        buying_power = _float(
            portfolio_data.get("buying_power") or portfolio_data.get("buyingPower")
        ) or 0
        cash = _float(portfolio_data.get("cash") or portfolio_data.get("cash_available")) or 0
        cash_pct = (cash / total * 100) if total > 0 else 100

        positions: list[Position] = []
        pos_list = positions_data
        if isinstance(positions_data, dict):
            pos_list = positions_data.get("results") or positions_data.get("positions") or []

        if isinstance(pos_list, list):
            for p in pos_list:
                if not isinstance(p, dict):
                    continue
                symbol = p.get("symbol") or p.get("instrument", {}).get("symbol", "")
                qty = _float(p.get("quantity") or p.get("shares_held")) or 0
                avg_cost = _float(p.get("average_buy_price") or p.get("averageCost")) or 0
                price = _float(p.get("last_price") or p.get("currentPrice")) or avg_cost
                mkt_val = _float(p.get("market_value") or p.get("marketValue")) or qty * price
                pnl_pct = ((price - avg_cost) / avg_cost * 100) if avg_cost > 0 else 0
                positions.append(
                    Position(
                        symbol=symbol,
                        quantity=qty,
                        average_cost=avg_cost,
                        current_price=price,
                        market_value=mkt_val,
                        unrealized_pnl_pct=pnl_pct,
                    )
                )

        return PortfolioState(
            total_value=total,
            buying_power=buying_power,
            cash_pct=cash_pct,
            positions=positions,
        )

    def check_daily_loss_limit(self, state: PortfolioState) -> bool:
        if state.daily_pnl_pct <= -self.risk.max_daily_loss_pct:
            log.warning(
                "daily_loss_limit_hit",
                daily_pnl_pct=state.daily_pnl_pct,
                limit=-self.risk.max_daily_loss_pct,
            )
            return False
        return True

    def generate_stop_loss_orders(self, state: PortfolioState) -> list[OrderProposal]:
        orders: list[OrderProposal] = []
        for pos in state.positions:
            if pos.unrealized_pnl_pct <= -self.risk.stop_loss_pct:
                orders.append(
                    OrderProposal(
                        symbol=pos.symbol,
                        side="sell",
                        quantity=pos.quantity,
                        rationale=f"Stop-loss: down {pos.unrealized_pnl_pct:.1f}%",
                    )
                )
            elif pos.unrealized_pnl_pct >= self.risk.take_profit_pct:
                trim_qty = pos.quantity * 0.5
                orders.append(
                    OrderProposal(
                        symbol=pos.symbol,
                        side="sell",
                        quantity=trim_qty,
                        rationale=f"Take-profit trim: up {pos.unrealized_pnl_pct:.1f}%",
                    )
                )
        return orders

    def size_order(
        self, signal: Signal, state: PortfolioState, quote_price: float
    ) -> RiskCheckResult:
        if not self.check_daily_loss_limit(state):
            return RiskCheckResult(False, None, "Daily loss limit reached — trading halted")

        if signal.action in (Action.SELL, Action.TRIM):
            pos = next((p for p in state.positions if p.symbol == signal.symbol), None)
            if not pos:
                return RiskCheckResult(False, None, f"No position in {signal.symbol} to sell")
            qty = pos.quantity if signal.action == Action.SELL else pos.quantity * 0.5
            return RiskCheckResult(
                True,
                OrderProposal(
                    symbol=signal.symbol,
                    side="sell",
                    quantity=qty,
                    signal=signal,
                    rationale=signal.rationale,
                ),
                "Sell order approved",
            )

        if signal.action != Action.BUY:
            return RiskCheckResult(False, None, "Hold — no action")

        if len(state.positions) >= self.risk.max_positions:
            return RiskCheckResult(False, None, f"Max positions ({self.risk.max_positions}) reached")

        if state.cash_pct < self.risk.min_cash_reserve_pct:
            return RiskCheckResult(
                False, None, f"Cash reserve below {self.risk.min_cash_reserve_pct}%"
            )

        target_pct = signal.target_weight_pct or (self.risk.max_position_pct / 2)
        target_pct = min(target_pct, self.risk.max_position_pct)
        target_usd = state.total_value * (target_pct / 100)
        target_usd = min(target_usd, self.risk.max_order_usd, state.buying_power)

        if target_usd < 10:
            return RiskCheckResult(False, None, "Order too small after risk sizing")

        # Check existing position concentration
        existing = next((p for p in state.positions if p.symbol == signal.symbol), None)
        if existing and state.total_value > 0:
            current_pct = (existing.market_value / state.total_value) * 100
            if current_pct >= self.risk.max_position_pct:
                return RiskCheckResult(
                    False, None, f"{signal.symbol} already at {current_pct:.1f}% (max {self.risk.max_position_pct}%)"
                )
            remaining_pct = self.risk.max_position_pct - current_pct
            target_usd = min(target_usd, state.total_value * remaining_pct / 100)

        return RiskCheckResult(
            True,
            OrderProposal(
                symbol=signal.symbol,
                side="buy",
                dollar_amount=round(target_usd, 2),
                signal=signal,
                rationale=signal.rationale,
            ),
            f"Buy ${target_usd:.2f} of {signal.symbol}",
        )

    def validate_orders(
        self, signals: list[Signal], state: PortfolioState, quotes: dict[str, dict]
    ) -> list[OrderProposal]:
        approved: list[OrderProposal] = []

        # Stop-loss / take-profit first
        approved.extend(self.generate_stop_loss_orders(state))

        for signal in signals:
            quote = quotes.get(signal.symbol, {})
            price = _float(
                quote.get("last_trade_price") or quote.get("lastTradePrice") or quote.get("price")
            ) or 100.0

            result = self.size_order(signal, state, price)
            if result.approved and result.order:
                approved.append(result.order)
                log.info("order_approved", symbol=signal.symbol, reason=result.reason)
            else:
                log.info("order_rejected", symbol=signal.symbol, reason=result.reason)

        return approved


def _float(val: object) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None
