"""Mean reversion strategy — buy quality names on short-term oversold conditions."""

from __future__ import annotations

from rhz.strategy.base import Action, MarketSnapshot, Signal, Strategy


def _rsi_from_indicator(indicator_data: dict | None) -> float | None:
    if not indicator_data:
        return None
    if isinstance(indicator_data, dict):
        value = indicator_data.get("value") or indicator_data.get("rsi")
        if value is not None:
            return float(value)
        data = indicator_data.get("data_points") or indicator_data.get("values") or []
        if data:
            last = data[-1]
            if isinstance(last, dict):
                return float(last.get("value") or last.get("rsi") or 50)
            return float(last)
    return None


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


class MeanReversionStrategy(Strategy):
    """Buy oversold quality stocks; sell overbought extended names."""

    name = "mean_reversion"

    def __init__(self, rsi_oversold: float = 30, rsi_overbought: float = 72):
        self.rsi_oversold = rsi_oversold
        self.rsi_overbought = rsi_overbought

    def analyze(self, snapshot: MarketSnapshot, universe: list[str]) -> list[Signal]:
        signals: list[Signal] = []

        for symbol in universe:
            if symbol in ("SPY", "VOO", "QQQ"):
                continue

            rsi = _rsi_from_indicator(snapshot.indicators.get(symbol))
            fund = snapshot.fundamentals.get(symbol, {}) or {}
            market_cap = fund.get("market_cap") or fund.get("marketCap")

            # Only mean-revert into large-cap quality names
            if market_cap and float(market_cap) < 50_000_000_000:
                continue

            closes = _extract_closes(snapshot.historicals.get(symbol, []))
            if len(closes) < 20:
                continue

            # Distance from 20-day mean
            sma20 = sum(closes[-20:]) / 20
            deviation_pct = ((closes[-1] - sma20) / sma20) * 100 if sma20 else 0

            if rsi is not None and rsi < self.rsi_oversold and deviation_pct < -3:
                conviction = min(100, 55 + (self.rsi_oversold - rsi) * 1.5)
                signals.append(
                    Signal(
                        symbol=symbol,
                        action=Action.BUY,
                        conviction=conviction,
                        strategy=self.name,
                        rationale=(
                            f"Oversold: RSI {rsi:.0f}, {deviation_pct:.1f}% below 20d SMA — "
                            f"quality name due for bounce"
                        ),
                        target_weight_pct=min(8, conviction / 12),
                    )
                )
            elif rsi is not None and rsi > self.rsi_overbought and deviation_pct > 5:
                conviction = min(100, 50 + (rsi - self.rsi_overbought))
                signals.append(
                    Signal(
                        symbol=symbol,
                        action=Action.TRIM,
                        conviction=conviction,
                        strategy=self.name,
                        rationale=(
                            f"Overbought: RSI {rsi:.0f}, {deviation_pct:.1f}% above 20d SMA — "
                            f"take profits"
                        ),
                    )
                )

        return sorted(signals, key=lambda s: s.conviction, reverse=True)
