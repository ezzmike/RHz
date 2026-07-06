"""Config tests."""

from rhz.config import StrategyWeights, load_config


def test_strategy_weights_defaults():
    config = load_config("config/default.yaml")
    weights = config.strategy.weights
    assert isinstance(weights, StrategyWeights)
    total = weights.momentum + weights.mean_reversion + weights.quality_factor
    assert abs(total - 1.0) < 0.01


def test_universe_includes_benchmark():
    config = load_config("config/default.yaml")
    assert "SPY" in config.strategy.universe
    assert len(config.strategy.universe) >= 10
