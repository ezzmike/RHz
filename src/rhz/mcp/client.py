"""Robinhood Trading MCP client wrapper."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx
import structlog
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

from rhz.config import AppConfig
from rhz.mcp.auth import OAuthCredentials, load_credentials

log = structlog.get_logger(__name__)


class RobinhoodMCPError(Exception):
    """Raised when a Robinhood MCP call fails."""


class RobinhoodMCPClient:
    """Thin async wrapper around Robinhood's Trading MCP server."""

    def __init__(self, config: AppConfig, credentials: OAuthCredentials | None = None):
        self.config = config
        self.credentials = credentials or load_credentials()
        self._session: ClientSession | None = None
        self._http_client: httpx.AsyncClient | None = None

    @property
    def mcp_url(self) -> str:
        return self.config.robinhood.mcp_url

    def _build_http_client(self) -> httpx.AsyncClient:
        headers: dict[str, str] = {"Accept": "application/json, text/event-stream"}
        if self.credentials:
            headers.update(self.credentials.auth_header())
        return httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(60.0, connect=15.0))

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[ClientSession]:
        """Open an authenticated MCP session."""
        if not self.credentials:
            raise RobinhoodMCPError(
                "No OAuth credentials found. Run `rhz auth` to connect your Robinhood account."
            )

        self._http_client = self._build_http_client()
        try:
            async with streamablehttp_client(
                self.mcp_url, http_client=self._http_client
            ) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    init = await session.initialize()
                    log.info(
                        "mcp_connected",
                        server=init.serverInfo.name if init.serverInfo else "unknown",
                        version=init.serverInfo.version if init.serverInfo else "unknown",
                    )
                    self._session = session
                    yield session
        finally:
            self._session = None
            if self._http_client:
                await self._http_client.aclose()
                self._http_client = None

    async def list_tools(self) -> list[str]:
        async with self.connect() as session:
            result = await session.list_tools()
            return [tool.name for tool in result.tools]

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        """Call an MCP tool and return parsed JSON content when possible."""
        async with self.connect() as session:
            result = await session.call_tool(name, arguments=arguments or {})
            return _parse_tool_result(result)

    # --- Convenience methods for common Robinhood tools ---

    async def get_accounts(self) -> Any:
        return await self.call_tool("get_accounts")

    async def get_portfolio(self, account_number: str | None = None) -> Any:
        args = {"account_number": account_number} if account_number else {}
        return await self.call_tool("get_portfolio", args)

    async def get_equity_positions(self, account_number: str | None = None) -> Any:
        args = {"account_number": account_number} if account_number else {}
        return await self.call_tool("get_equity_positions", args)

    async def get_equity_quotes(self, symbols: list[str]) -> Any:
        return await self.call_tool("get_equity_quotes", {"symbols": symbols[:20]})

    async def get_equity_historicals(
        self, symbol: str, interval: str = "day", span: str = "year"
    ) -> Any:
        return await self.call_tool(
            "get_equity_historicals",
            {"symbol": symbol, "interval": interval, "span": span},
        )

    async def get_equity_technical_indicators(
        self, symbol: str, indicator: str, span: str = "year"
    ) -> Any:
        return await self.call_tool(
            "get_equity_technical_indicators",
            {"symbol": symbol, "indicator": indicator, "span": span},
        )

    async def get_equity_fundamentals(self, symbol: str) -> Any:
        return await self.call_tool("get_equity_fundamentals", {"symbol": symbol})

    async def search(self, query: str) -> Any:
        return await self.call_tool("search", {"query": query})

    async def review_equity_order(self, order: dict[str, Any]) -> Any:
        return await self.call_tool("review_equity_order", order)

    async def place_equity_order(self, order: dict[str, Any]) -> Any:
        return await self.call_tool("place_equity_order", order)

    async def cancel_equity_order(self, order_id: str) -> Any:
        return await self.call_tool("cancel_equity_order", {"order_id": order_id})

    async def get_realized_pnl(self, start_date: str, end_date: str) -> Any:
        return await self.call_tool(
            "get_realized_pnl", {"start_date": start_date, "end_date": end_date}
        )

    async def get_index_quotes(self, symbols: list[str]) -> Any:
        return await self.call_tool("get_index_quotes", {"symbols": symbols})


def _parse_tool_result(result: Any) -> Any:
    """Extract structured data from MCP tool results."""
    if not result.content:
        return None

    texts = []
    for block in result.content:
        text = getattr(block, "text", None)
        if text:
            texts.append(text)

    if not texts:
        return None

    combined = "\n".join(texts)
    try:
        return json.loads(combined)
    except json.JSONDecodeError:
        return combined
