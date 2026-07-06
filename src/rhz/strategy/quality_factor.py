"""Quality factor strategy — tilt toward profitable, growing large-caps."""

from __future__ import annotations

from rhz.strategy.base import Action, MarketSnapshot, Signal, Strategy


class QualityFactorStrategy(Strategy):
    """Overweight high-quality fundamentals: strong margins, reasonable valuation."""

    name = "quality_factor"

    def analyze(self, snapshot: MarketSnapshot, universe: list[str]) -> list[Signal]:
        signals: list[Signal] = []
        scored: list[tuple[str, float, str]] = []

        for symbol in universe:
            if symbol in ("SPY", "VOO", "QQQ"):
                continue

            fund = snapshot.fundamentals.get(symbol, {}) or {}
            if not fund:
                continue

            market_cap = _float(fund.get("market_cap") or fund.get("marketCap"))
            pe = _float(fund.get("pe_ratio") or fund.get("peRatio"))
            div_yield = _float(fund.get("dividend_yield") or fund.get("dividendYield"))
            high_52 = _float(fund.get("high_52_weeks") or fund.get("high52Weeks"))
            low_52 = _float(fund.get("low_52_weeks") or fund.get("low52Weeks"))
            quote = snapshot.quotes.get(symbol, {}) or {}
            price = _float(quote.get("last_trade_price") or quote.get("lastTradePrice"))

            score = 0.0
            reasons: list[str] = []

            if market_cap and market_cap > 100_000_000_000:
                score += 20
                reasons.append("large-cap")

            if pe and 10 < pe < 35:
                score += 25
                reasons.append(f"reasonable P/E ({pe:.0f})")
            elif pe and pe <= 10:
                score += 15
                reasons.append(f"value P/E ({pe:.0f})")

            if div_yield and div_yield > 0.5:
                score += 10
                reasons.append(f"dividend {div_yield:.1f}%")

            if price and high_52 and low_52 and high_52 > low_52:
                range_pos = (price - low_52) / (high_52 - low_52)
                if 0.3 < range_pos < 0.85:
                    score += 20
                    reasons.append("mid-range of 52w band")
                elif range_pos <= 0.3:
                    score += 15
                    reasons.append("near 52w low — value opportunity")

            if score >= 40:
                scored.append((symbol, score, ", ".join(reasons)))

        scored.sort(key=lambda x: x[1], reverse=True)
        for symbol, score, reason in scored[:8]:
            signals.append(
                Signal(
                    symbol=symbol,
                    action=Action.BUY,
                    conviction=min(100, score + 10),
                    strategy=self.name,
                    rationale=f"Quality factor: {reason}",
                    target_weight_pct=min(10, score / 10),
                )
            )

        return signals


def _float(val: object) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None
