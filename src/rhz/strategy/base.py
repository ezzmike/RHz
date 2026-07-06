"""Trading strategy base types and signal models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum


class Action(str, Enum):
    BUY = "buy"
    SELL = "sell"
    HOLD = "hold"
    TRIM = "trim"


@dataclass
class Signal:
    symbol: str
    action: Action
    conviction: float  # 0-100
    strategy: str
    rationale: str
    target_weight_pct: float | None = None
    suggested_usd: float | None = None


@dataclass
class MarketSnapshot:
    quotes: dict[str, dict] = field(default_factory=dict)
    historicals: dict[str, list] = field(default_factory=dict)
    fundamentals: dict[str, dict] = field(default_factory=dict)
    indicators: dict[str, dict] = field(default_factory=dict)
    benchmark_return_pct: float | None = None


class Strategy(ABC):
    name: str

    @abstractmethod
    def analyze(self, snapshot: MarketSnapshot, universe: list[str]) -> list[Signal]:
        """Return trading signals for the given market snapshot."""
