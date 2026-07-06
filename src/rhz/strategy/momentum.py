"""Momentum strategy — buy relative strength leaders vs benchmark."""

from __future__ import annotations

from rhz.strategy.base import Action, MarketSnapshot, Signal, Strategy


def _pct_change(prices: list[float], periods: int) -> float | None:
    if len(prices) < periods + 1:
        return None
    start = prices[-(periods + 1)]
    end = prices[-1]
    if start == 0:
        return None
    return ((end - start) / start) * 100


def _extract_closes(historical: list | dict) -> list[float]:
    if isinstance(historical, dict):
        data = historical.get("data_points") or historical.get("historicals") or []
    else:
        data = historical
    closes = []
    for bar in data:
        if isinstance(bar, dict):
            close = bar.get("close_price") or bar.get("close") or bar.get("c")
            if close is not None:
                closes.append(float(close))
    return closes


class MomentumStrategy(Strategy):
    """Relative strength momentum — overweight stocks outperforming SPY."""

    name = "momentum"

    def __init__(self, lookback_short: int = 21, lookback_long: int = 63):
        self.lookback_short = lookback_short
        self.lookback_long = lookback_long

    def analyze(self, snapshot: MarketSnapshot, universe: list[str]) -> list[Signal]:
        signals: list[Signal] = []
        benchmark = "SPY"
        bench_hist = snapshot.historicals.get(benchmark, [])
        bench_closes = _extract_closes(bench_hist)
        bench_return = _pct_change(bench_closes, self.lookback_long)

        for symbol in universe:
            if symbol in ("SPY", "VOO", "QQQ"):
                continue

            hist = snapshot.historicals.get(symbol, [])
            closes = _extract_closes(hist)
            if len(closes) < self.lookback_long + 1:
                continue

            short_ret = _pct_change(closes, self.lookback_short)
            long_ret = _pct_change(closes, self.lookback_long)
            if short_ret is None or long_ret is None:
                continue

            relative_strength = long_ret - (bench_return or 0)
            short_momentum = short_ret

            # Strong momentum: positive RS and accelerating short-term
            if relative_strength > 5 and short_momentum > 0:
                conviction = min(100, 50 + relative_strength * 2 + short_momentum)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action=Action.BUY,
                        conviction=conviction,
                        strategy=self.name,
                        rationale=(
                            f"Outperforming SPY by {relative_strength:.1f}% over "
                            f"{self.lookback_long}d with positive {self.lookback_short}d momentum"
                        ),
                        target_weight_pct=min(12, conviction / 10),
                    )
                )
            elif relative_strength < -10 and short_momentum < -3:
                conviction = min(100, 40 + abs(relative_strength))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action=Action.SELL,
                        conviction=conviction,
                        strategy=self.name,
                        rationale=(
                            f"Underperforming SPY by {abs(relative_strength):.1f}% with "
                            f"negative momentum — rotate out"
                        ),
                    )
                )

        return sorted(signals, key=lambda s: s.conviction, reverse=True)
