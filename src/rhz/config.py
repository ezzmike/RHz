"""Configuration loading and validation."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class RobinhoodConfig(BaseModel):
    mcp_url: str = "https://agent.robinhood.com/mcp/trading"
    agentic_account_label: str = "agentic"


class AgentConfig(BaseModel):
    provider: str = "anthropic"
    model: str = "claude-sonnet-4-20250514"
    max_iterations: int = 15
    temperature: float = 0.2


class StrategyWeights(BaseModel):
    momentum: float = 0.45
    mean_reversion: float = 0.25
    quality_factor: float = 0.30


class StrategyConfig(BaseModel):
    benchmark_symbol: str = "SPY"
    universe: list[str] = Field(default_factory=list)
    weights: StrategyWeights = Field(default_factory=StrategyWeights)
    rebalance_threshold_pct: float = 5.0
    min_conviction_score: int = 65


class RiskConfig(BaseModel):
    max_position_pct: float = 15.0
    max_sector_pct: float = 30.0
    max_positions: int = 12
    stop_loss_pct: float = 8.0
    take_profit_pct: float = 25.0
    max_daily_loss_pct: float = 3.0
    min_cash_reserve_pct: float = 5.0
    max_order_usd: float = 5000.0


class ExecutionConfig(BaseModel):
    dry_run: bool = True
    require_order_review: bool = True
    schedule_cron: str = "30 10,14 * * 1-5"
    timezone: str = "America/New_York"


class TrackingConfig(BaseModel):
    data_dir: str = "~/.rhz/data"
    performance_windows_days: list[int] = Field(default_factory=lambda: [7, 30, 90, 365])


class AppConfig(BaseModel):
    robinhood: RobinhoodConfig = Field(default_factory=RobinhoodConfig)
    agent: AgentConfig = Field(default_factory=AgentConfig)
    strategy: StrategyConfig = Field(default_factory=StrategyConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    tracking: TrackingConfig = Field(default_factory=TrackingConfig)


class EnvSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    anthropic_api_key: str | None = None
    openai_api_key: str | None = None
    rhz_config_path: str | None = None
    rhz_credentials_path: str | None = None
    rhz_dry_run: bool | None = None


def _expand_path(path: str) -> Path:
    return Path(os.path.expanduser(path)).resolve()


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load YAML config and apply environment overrides."""
    env = EnvSettings()
    path = _expand_path(config_path or env.rhz_config_path or "config/default.yaml")

    raw: dict[str, Any] = {}
    if path.exists():
        with path.open() as f:
            raw = yaml.safe_load(f) or {}

    config = AppConfig.model_validate(raw)

    if env.rhz_dry_run is not None:
        config.execution.dry_run = env.rhz_dry_run

    return config


def credentials_path() -> Path:
    env = EnvSettings()
    return _expand_path(env.rhz_credentials_path or "~/.rhz/credentials.json")


def data_dir(config: AppConfig) -> Path:
    path = _expand_path(config.tracking.data_dir)
    path.mkdir(parents=True, exist_ok=True)
    return path
