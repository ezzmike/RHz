"""RHz command-line interface."""

from __future__ import annotations

import asyncio
import json
import webbrowser

import click
import structlog
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from rhz import __version__
from rhz.config import load_config
from rhz.mcp.auth import OAuthCredentials, credentials_exist, load_credentials, save_credentials
from rhz.mcp.client import RobinhoodMCPClient, RobinhoodMCPError
from rhz.runner import run_once, run_scheduled
from rhz.tracking.performance import PerformanceTracker

console = Console()
log = structlog.get_logger()


def _setup_logging(verbose: bool) -> None:
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer() if verbose else structlog.processors.JSONRenderer(),
        ]
    )


@click.group()
@click.version_option(__version__, prog_name="rhz")
@click.option("-v", "--verbose", is_flag=True, help="Enable verbose logging")
@click.option("-c", "--config", "config_path", default=None, help="Path to config YAML")
@click.pass_context
def main(ctx: click.Context, verbose: bool, config_path: str | None) -> None:
    """RHz — Robinhood Agentic Trading Bot. Beat the S&P 500."""
    _setup_logging(verbose)
    ctx.ensure_object(dict)
    ctx.obj["config"] = load_config(config_path)


@main.command()
@click.option(
    "--token", prompt="Paste your OAuth access token from Robinhood MCP auth", hide_input=True
)
@click.option("--refresh-token", default=None, help="OAuth refresh token (optional)")
@click.pass_context
def auth(ctx: click.Context, token: str, refresh_token: str | None) -> None:
    """Store Robinhood OAuth credentials.

    To obtain a token:
    1. Connect Robinhood MCP in Cursor: Settings → Tools & MCPs → https://agent.robinhood.com/mcp/trading
    2. Complete OAuth in your browser and open your Agentic account
    3. Export the access token from your MCP client, or paste it here
  """
    creds = OAuthCredentials(access_token=token, refresh_token=refresh_token)
    path = save_credentials(creds)
    console.print(f"[green]Credentials saved to {path}[/green]")
    console.print(
        "\n[dim]Tip: You can also authenticate by connecting the MCP in Cursor and "
        "copying the token from your MCP client's credential store.[/dim]"
    )


@main.command("auth-guide")
def auth_guide() -> None:
    """Show step-by-step Robinhood MCP authentication instructions."""
    guide = """
[bold]Robinhood Agentic Trading — Setup Guide[/bold]

[yellow]Prerequisites:[/yellow]
  • Robinhood individual account in good standing
  • Agentic trading access (rolling out — check your email)
  • Desktop browser for OAuth

[bold cyan]Step 1: Connect MCP in Cursor[/bold cyan]
  Settings → Tools & MCPs → Connect
  URL: https://agent.robinhood.com/mcp/trading

[bold cyan]Step 2: Authenticate[/bold cyan]
  Complete OAuth in browser → Open your Agentic account → Fund it

[bold cyan]Step 3: Store credentials for RHz[/bold cyan]
  rhz auth --token <your-oauth-access-token>

[bold cyan]Step 4: Configure[/bold cyan]
  cp .env.example .env  # Add ANTHROPIC_API_KEY
  Edit config/default.yaml as needed

[bold cyan]Step 5: Dry-run first[/bold cyan]
  rhz run-once        # Analyze + review orders, no trades
  rhz status          # Check performance vs SPY

[bold cyan]Step 6: Go live (when ready)[/bold cyan]
  Set execution.dry_run: false in config/default.yaml
  rhz run             # Start scheduled autonomous trading

[red]⚠ Risk Disclosure:[/red]
  You are responsible for all trades. Start with a small Agentic account balance.
  Past performance does not guarantee future results. This bot does not guarantee
  S&P 500 outperformance.
"""
    console.print(Panel(guide, title="RHz Setup", border_style="blue"))
    webbrowser.open("https://robinhood.com/us/en/support/articles/agentic-trading-overview/")


@main.command()
@click.pass_context
def status(ctx: click.Context) -> None:
    """Show portfolio status and performance vs SPY."""
    config = ctx.obj["config"]

    if not credentials_exist():
        console.print("[red]Not authenticated. Run `rhz auth-guide` first.[/red]")
        raise SystemExit(1)

    async def _status():
        client = RobinhoodMCPClient(config)
        tracker = PerformanceTracker(config, client)

        try:
            portfolio = await client.get_portfolio()
            positions = await client.get_equity_positions()
        except RobinhoodMCPError as e:
            console.print(f"[red]MCP error: {e}[/red]")
            raise SystemExit(1)

        report = tracker.generate_report()

        table = Table(title="Portfolio Status")
        table.add_column("Metric", style="cyan")
        table.add_column("Value", style="green")

        if isinstance(portfolio, dict):
            equity = portfolio.get("equity") or portfolio.get("total_value", "N/A")
            buying_power = portfolio.get("buying_power") or portfolio.get("buyingPower", "N/A")
            table.add_row("Portfolio Value", f"${float(equity):,.2f}" if equity != "N/A" else "N/A")
            table.add_row("Buying Power", f"${float(buying_power):,.2f}" if buying_power != "N/A" else "N/A")

        pos_count = 0
        if isinstance(positions, (list, dict)):
            pos_list = positions if isinstance(positions, list) else positions.get("results", [])
            pos_count = len(pos_list)
        table.add_row("Open Positions", str(pos_count))

        if report.latest:
            alpha_style = "green" if report.beating_benchmark else "red"
            table.add_row("Portfolio Return", f"{report.latest.portfolio_return_pct:+.2f}%")
            table.add_row("SPY Return", f"{report.latest.benchmark_return_pct:+.2f}%")
            table.add_row("Alpha vs SPY", f"[{alpha_style}]{report.latest.alpha_pct:+.2f}%[/{alpha_style}]")

        console.print(table)

        if report.windows:
            wtable = Table(title="Performance Windows")
            wtable.add_column("Window")
            wtable.add_column("Portfolio")
            wtable.add_column("SPY")
            wtable.add_column("Alpha")
            for window, data in report.windows.items():
                alpha = data["alpha_pct"]
                style = "green" if alpha > 0 else "red"
                wtable.add_row(
                    window,
                    f"{data['portfolio_return_pct']:+.2f}%",
                    f"{data['benchmark_return_pct']:+.2f}%",
                    f"[{style}]{alpha:+.2f}%[/{style}]",
                )
            console.print(wtable)

    asyncio.run(_status())


@main.command("run-once")
@click.pass_context
def run_once_cmd(ctx: click.Context) -> None:
    """Run a single trading cycle (respects dry_run setting)."""
    config = ctx.obj["config"]

    if not credentials_exist():
        console.print("[red]Not authenticated. Run `rhz auth-guide` first.[/red]")
        raise SystemExit(1)

    async def _run():
        result = await run_once(config)
        console.print(Panel(json.dumps(result, indent=2, default=str), title="Cycle Result"))

    asyncio.run(_run())


@main.command()
@click.pass_context
def run(ctx: click.Context) -> None:
    """Start scheduled autonomous trading (runs on cron schedule)."""
    config = ctx.obj["config"]

    if not credentials_exist():
        console.print("[red]Not authenticated. Run `rhz auth-guide` first.[/red]")
        raise SystemExit(1)

    if config.execution.dry_run:
        console.print("[yellow]Running in DRY RUN mode — no real orders will be placed.[/yellow]")
    else:
        console.print("[red bold]LIVE MODE — real orders will be placed in your Agentic account![/red bold]")
        if not click.confirm("Are you sure you want to start live trading?"):
            raise SystemExit(0)

    console.print(f"Schedule: {config.execution.schedule_cron} ({config.execution.timezone})")
    run_scheduled(config)


@main.command()
@click.pass_context
def tools(ctx: click.Context) -> None:
    """List available Robinhood MCP tools."""
    config = ctx.obj["config"]

    async def _tools():
        client = RobinhoodMCPClient(config)
        try:
            tool_names = await client.list_tools()
            table = Table(title="Robinhood MCP Tools")
            table.add_column("#", style="dim")
            table.add_column("Tool", style="cyan")
            for i, name in enumerate(tool_names, 1):
                table.add_row(str(i), name)
            console.print(table)
        except RobinhoodMCPError as e:
            console.print(f"[red]Error: {e}[/red]")

    asyncio.run(_tools())


@main.command()
@click.pass_context
@click.option("--limit", default=10, help="Number of recent trades to show")
def journal(ctx: click.Context, limit: int) -> None:
    """Show recent trade journal entries."""
    from rhz.tracking.journal import TradeJournal

    config = ctx.obj["config"]
    j = TradeJournal(config)
    records = j.recent(limit)

    if not records:
        console.print("[dim]No trades recorded yet.[/dim]")
        return

    table = Table(title="Trade Journal")
    table.add_column("Time", style="dim")
    table.add_column("Symbol", style="cyan")
    table.add_column("Side")
    table.add_column("Amount")
    table.add_column("Status")
    table.add_column("Dry Run")

    for r in records:
        amount = f"${r.dollar_amount:.2f}" if r.dollar_amount else f"{r.quantity} shares"
        table.add_row(
            r.timestamp[:19],
            r.symbol,
            r.side.upper(),
            amount,
            r.status,
            "yes" if r.dry_run else "no",
        )
    console.print(table)
