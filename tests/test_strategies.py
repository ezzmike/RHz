"""Tests for RHz trading bot."""

from rhz.config import AppConfig, load_config
from rhz.risk.manager import RiskManager
from rhz.strategy.base import Action, MarketSnapshot, Signal
from rhz.strategy.mean_reversion import MeanReversionStrategy
from rhz.strategy.momentum import MomentumStrategy
from rhz.strategy.quality_factor import QualityFactorStrategy


def test_load_config_defaults():
    config = load_config("config/default.yaml")
    assert isinstance(config, AppConfig)
    assert config.strategy.benchmark_symbol == "SPY"
    assert config.execution.dry_run is True
    assert config.risk.max_position_pct == 15.0


def test_momentum_strategy_buy_signal():
    strategy = MomentumStrategy(lookback_short=5, lookback_long=10)
    snapshot = MarketSnapshot()

    # SPY flat
    snapshot.historicals["SPY"] = [{"close_price": 100 + i * 0.1} for i in range(15)]

    # AAPL strong uptrend
    snapshot.historicals["AAPL"] = [{"close_price": 100 + i * 2} for i in range(15)]

    signals = strategy.analyze(snapshot, ["SPY", "AAPL"])
    buy_signals = [s for s in signals if s.action == Action.BUY]
    assert len(buy_signals) >= 1
    assert buy_signals[0].symbol == "AAPL"
    assert buy_signals[0].conviction > 50


def test_mean_reversion_oversold():
    strategy = MeanReversionStrategy(rsi_oversold=30, rsi_overbought=72)
    snapshot = MarketSnapshot()
    snapshot.indicators["MSFT"] = {"value": 25}
    snapshot.fundamentals["MSFT"] = {"market_cap": 3_000_000_000_000}
    snapshot.historicals["MSFT"] = [{"close_price": 400 - i * 2} for i in range(25)]

    signals = strategy.analyze(snapshot, ["MSFT"])
    assert any(s.action == Action.BUY for s in signals)


def test_quality_factor_scoring():
    strategy = QualityFactorStrategy()
    snapshot = MarketSnapshot()
    snapshot.quotes["JPM"] = {"last_trade_price": 200}
    snapshot.fundamentals["JPM"] = {
        "market_cap": 500_000_000_000,
        "pe_ratio": 12,
        "dividend_yield": 2.5,
        "high_52_weeks": 220,
        "low_52_weeks": 150,
    }

    signals = strategy.analyze(snapshot, ["JPM"])
    assert len(signals) >= 1
    assert signals[0].symbol == "JPM"


def test_risk_manager_position_limit():
    config = load_config("config/default.yaml")
    rm = RiskManager(config)

    state = rm.parse_portfolio(
        {"equity": 10000, "buying_power": 5000, "cash": 2000},
        [],
    )

    signal = Signal(
        symbol="NVDA",
        action=Action.BUY,
        conviction=80,
        strategy="test",
        rationale="test buy",
        target_weight_pct=10,
    )

    result = rm.size_order(signal, state, 500.0)
    assert result.approved
    assert result.order is not None
    assert result.order.dollar_amount <= config.risk.max_order_usd


def test_risk_manager_daily_loss_halt():
    config = load_config("config/default.yaml")
    rm = RiskManager(config)

    state = rm.parse_portfolio({"equity": 10000, "buying_power": 1000, "cash": 1000}, [])
    state.daily_pnl_pct = -5.0

    signal = Signal(
        symbol="AAPL", action=Action.BUY, conviction=90,
        strategy="test", rationale="test",
    )
    result = rm.size_order(signal, state, 150.0)
    assert not result.approved
    assert "Daily loss limit" in result.reason


def test_risk_manager_stop_loss():
    config = load_config("config/default.yaml")
    rm = RiskManager(config)

    from rhz.risk.manager import PortfolioState, Position

    state = PortfolioState(
        total_value=10000,
        buying_power=5000,
        cash_pct=20,
        positions=[
            Position(
                symbol="TSLA", quantity=10, average_cost=300,
                current_price=250, market_value=2500, unrealized_pnl_pct=-16.7,
            )
        ],
    )

    orders = rm.generate_stop_loss_orders(state)
    assert len(orders) == 1
    assert orders[0].symbol == "TSLA"
    assert orders[0].side == "sell"
