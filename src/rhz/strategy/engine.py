"""Strategy engine — combines multiple strategies with configurable weights."""

from __future__ import annotations

from collections import defaultdict

import structlog

from rhz.config import AppConfig
from rhz.mcp.client import RobinhoodMCPClient
from rhz.strategy.base import Action, MarketSnapshot, Signal, Strategy
from rhz.strategy.mean_reversion import MeanReversionStrategy
from rhz.strategy.momentum import MomentumStrategy
from rhz.strategy.quality_factor import QualityFactorStrategy

log = structlog.get_logger(__name__)


class StrategyEngine:
    """Fetches market data and runs all configured strategies."""

    def __init__(self, config: AppConfig, client: RobinhoodMCPClient):
        self.config = config
        self.client = client
        self.strategies: list[Strategy] = [
            MomentumStrategy(),
            MeanReversionStrategy(),
            QualityFactorStrategy(),
        ]
        self.weights = {
            "momentum": config.strategy.weights.momentum,
            "mean_reversion": config.strategy.weights.mean_reversion,
            "quality_factor": config.strategy.weights.quality_factor,
        }

    async def build_snapshot(self) -> MarketSnapshot:
        universe = self.config.strategy.universe
        benchmark = self.config.strategy.benchmark_symbol
        all_symbols = list(dict.fromkeys(universe + [benchmark]))

        snapshot = MarketSnapshot()

        # Batch quote fetch (max 20 per call)
        for i in range(0, len(all_symbols), 20):
            batch = all_symbols[i : i + 20]
            try:
                quotes = await self.client.get_equity_quotes(batch)
                if isinstance(quotes, dict):
                    for item in quotes.get("results", quotes.get("quotes", [quotes])):
                        if isinstance(item, dict) and "symbol" in item:
                            snapshot.quotes[item["symbol"]] = item
                        elif isinstance(item, dict):
                            sym = item.get("symbol")
                            if sym:
                                snapshot.quotes[sym] = item
                elif isinstance(quotes, list):
                    for item in quotes:
                        if isinstance(item, dict) and "symbol" in item:
                            snapshot.quotes[item["symbol"]] = item
            except Exception as e:
                log.warning("quote_fetch_failed", batch=batch, error=str(e))

        # Historicals and indicators for each symbol
        for symbol in universe:
            if symbol in ("SPY", "VOO", "QQQ"):
                continue
            try:
                hist = await self.client.get_equity_historicals(symbol, interval="day", span="year")
                snapshot.historicals[symbol] = hist or []
            except Exception as e:
                log.warning("historical_fetch_failed", symbol=symbol, error=str(e))

            try:
                rsi = await self.client.get_equity_technical_indicators(
                    symbol, indicator="rsi", span="year"
                )
                snapshot.indicators[symbol] = rsi or {}
            except Exception as e:
                log.warning("indicator_fetch_failed", symbol=symbol, error=str(e))

            try:
                fund = await self.client.get_equity_fundamentals(symbol)
                snapshot.fundamentals[symbol] = fund or {}
            except Exception as e:
                log.warning("fundamentals_fetch_failed", symbol=symbol, error=str(e))

        # Benchmark historical
        try:
            bench_hist = await self.client.get_equity_historicals(
                benchmark, interval="day", span="year"
            )
            snapshot.historicals[benchmark] = bench_hist or []
        except Exception as e:
            log.warning("benchmark_fetch_failed", error=str(e))

        return snapshot

    def combine_signals(self, all_signals: list[Signal]) -> list[Signal]:
        """Merge signals across strategies, weighting conviction scores."""
        by_symbol: dict[str, list[Signal]] = defaultdict(list)
        for sig in all_signals:
            by_symbol[sig.symbol].append(sig)

        combined: list[Signal] = []
        min_conviction = self.config.strategy.min_conviction_score

        for symbol, sigs in by_symbol.items():
            buy_score = 0.0
            sell_score = 0.0
            rationales: list[str] = []
            target_weight = 0.0

            for sig in sigs:
                weight = self.weights.get(sig.strategy, 0.33)
                if sig.action in (Action.BUY, Action.HOLD):
                    buy_score += sig.conviction * weight
                elif sig.action in (Action.SELL, Action.TRIM):
                    sell_score += sig.conviction * weight
                rationales.append(f"[{sig.strategy}] {sig.rationale}")
                if sig.target_weight_pct:
                    target_weight = max(target_weight, sig.target_weight_pct)

            if buy_score > sell_score and buy_score >= min_conviction:
                combined.append(
                    Signal(
                        symbol=symbol,
                        action=Action.BUY,
                        conviction=buy_score,
                        strategy="combined",
                        rationale=" | ".join(rationales),
                        target_weight_pct=target_weight,
                    )
                )
            elif sell_score > buy_score and sell_score >= min_conviction:
                combined.append(
                    Signal(
                        symbol=symbol,
                        action=Action.SELL if sell_score > buy_score * 1.2 else Action.TRIM,
                        conviction=sell_score,
                        strategy="combined",
                        rationale=" | ".join(rationales),
                    )
                )

        return sorted(combined, key=lambda s: s.conviction, reverse=True)

    async def run(self) -> list[Signal]:
        snapshot = await self.build_snapshot()
        all_signals: list[Signal] = []
        universe = self.config.strategy.universe

        for strategy in self.strategies:
            try:
                signals = strategy.analyze(snapshot, universe)
                log.info("strategy_signals", strategy=strategy.name, count=len(signals))
                all_signals.extend(signals)
            except Exception as e:
                log.error("strategy_failed", strategy=strategy.name, error=str(e))

        combined = self.combine_signals(all_signals)
        log.info("combined_signals", count=len(combined))
        return combined
