"""Trade journal for audit trail."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from rhz.config import AppConfig, data_dir
from rhz.risk.manager import OrderProposal


@dataclass
class TradeRecord:
    timestamp: str
    symbol: str
    side: str
    quantity: float | None
    dollar_amount: float | None
    rationale: str
    dry_run: bool
    review_result: dict | None = None
    order_result: dict | None = None
    status: str = "proposed"


class TradeJournal:
    def __init__(self, config: AppConfig):
        self.path = data_dir(config) / "trades.jsonl"

    def record(
        self,
        order: OrderProposal,
        dry_run: bool,
        review_result: dict | None = None,
        order_result: dict | None = None,
        status: str = "proposed",
    ) -> TradeRecord:
        record = TradeRecord(
            timestamp=datetime.now(UTC).isoformat(),
            symbol=order.symbol,
            side=order.side,
            quantity=order.quantity,
            dollar_amount=order.dollar_amount,
            rationale=order.rationale,
            dry_run=dry_run,
            review_result=review_result,
            order_result=order_result,
            status=status,
        )
        with self.path.open("a") as f:
            f.write(json.dumps(asdict(record)) + "\n")
        return record

    def recent(self, limit: int = 20) -> list[TradeRecord]:
        if not self.path.exists():
            return []
        lines = self.path.read_text().strip().split("\n")
        records = []
        for line in lines[-limit:]:
            if line:
                records.append(TradeRecord(**json.loads(line)))
        return records
