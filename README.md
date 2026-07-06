# RHz — Robinhood Agentic Trading Bot

An autonomous trading agent for your [Robinhood Agentic account](https://robinhood.com/us/en/support/articles/agentic-trading-overview/) that aims to outperform the S&P 500 through quantitative strategies, strict risk management, and LLM-driven decision making.

## How It Works

```mermaid
flowchart LR
    A[Robinhood MCP] -->|market data| B[Strategy Engine]
    B -->|signals| C[Risk Manager]
    C -->|approved orders| D[Order Executor]
    D -->|review + place| A
    E[Performance Tracker] -->|alpha vs SPY| F[LLM Agent]
    D --> E
    C --> F
```

RHz connects to Robinhood's official Trading MCP (`https://agent.robinhood.com/mcp/trading`) and runs three complementary strategies:

| Strategy | Weight | Approach |
|----------|--------|----------|
| **Momentum** | 45% | Buy stocks with positive relative strength vs SPY |
| **Mean Reversion** | 25% | Buy oversold large-cap quality names (RSI < 30) |
| **Quality Factor** | 30% | Tilt toward profitable large-caps with reasonable valuation |

Every order passes through risk checks (position limits, stop-losses, daily loss caps) and `review_equity_order` before placement. Performance is tracked continuously against SPY as the benchmark.

## Quick Start

### 1. Prerequisites

- Robinhood individual account in good standing
- [Agentic trading access](https://robinhood.com/us/en/support/articles/agentic-trading-overview/) (rolling out)
- Python 3.11+
- An LLM API key (Anthropic or OpenAI)

### 2. Install

```bash
git clone https://github.com/ezzmike/RHz.git
cd RHz
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### 3. Connect Robinhood

**Option A — via Cursor (recommended):**

1. Open Cursor Settings → Tools & MCPs → Connect
2. Add MCP URL: `https://agent.robinhood.com/mcp/trading`
3. Complete OAuth in browser and open your Agentic account
4. Fund your Agentic account with capital you're comfortable risking

**Option B — store token manually:**

```bash
rhz auth-guide    # Shows full setup instructions
rhz auth          # Paste OAuth access token
```

### 4. Configure

```bash
cp .env.example .env
# Add your ANTHROPIC_API_KEY or OPENAI_API_KEY
```

Edit `config/default.yaml` to tune strategy weights, risk limits, and universe. **Dry run is enabled by default** — the bot analyzes and reviews orders but does not place them.

### 5. Run

```bash
rhz status          # Portfolio + alpha vs SPY
rhz tools           # List available Robinhood MCP tools
rhz run-once        # Single cycle (dry run)
rhz journal         # View trade history

# When ready for live trading:
# Set execution.dry_run: false in config/default.yaml
rhz run             # Start scheduled autonomous trading
```

## Risk Controls

| Control | Default | Description |
|---------|---------|-------------|
| Max position | 15% | No single stock exceeds 15% of portfolio |
| Max positions | 12 | Diversification cap |
| Stop loss | -8% | Auto-sell on position drawdown |
| Take profit | +25% | Trim 50% of position |
| Daily loss limit | -3% | Halt trading for the day |
| Cash reserve | 5% | Minimum cash buffer |
| Max order | $5,000 | Per-trade dollar cap |
| Order review | Required | `review_equity_order` before every trade |

## Performance Tracking

RHz records portfolio snapshots and computes alpha (portfolio return minus SPY return) over 7, 30, 90, and 365-day windows. Data is stored locally in `~/.rhz/data/`.

```bash
rhz status
```

## Project Structure

```
RHz/
├── config/default.yaml     # Strategy, risk, and execution settings
├── src/rhz/
│   ├── agent/              # LLM orchestrator and prompts
│   ├── mcp/                # Robinhood MCP client + OAuth
│   ├── risk/               # Position sizing and guardrails
│   ├── strategy/           # Momentum, mean reversion, quality factor
│   ├── tracking/           # Performance vs SPY, trade journal
│   ├── cli.py              # Command-line interface
│   └── runner.py           # Scheduled execution
└── tests/
```

## Scheduling

By default, the bot runs at **10:30 AM and 2:30 PM ET** on weekdays. Customize in `config/default.yaml`:

```yaml
execution:
  schedule_cron: "30 10,14 * * 1-5"
  timezone: "America/New_York"
```

## Disclaimer

**This software is for educational purposes.** Trading involves substantial risk of loss. You are solely responsible for all trades placed in your Robinhood Agentic account. RHz does not guarantee outperformance of the S&P 500 or any positive returns. Past performance does not guarantee future results. Review [Robinhood's agentic trading disclosures](https://robinhood.com/us/en/support/articles/agentic-trading-overview/) before use.

## License

MIT
