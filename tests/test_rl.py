from __future__ import annotations

import json

import pytest

from src.rl.dqn import (
    ACTION_NAMES,
    OBSERVATION_CONTRACT,
    OBSERVATION_RADIUS,
    checkpoint_path,
    encode_engine,
    list_checkpoints,
    observation_size,
)
from src.rl.training import TrainingConfig
from src.utils.generator import generate_scenario
from src.utils.serializer import build_engine_from_scenario_definition


def test_bundled_checkpoint_metadata_matches_network_contract() -> None:
    checkpoints = {item["name"]: item for item in list_checkpoints()}

    summary = checkpoints["utilitarian_rescue_dqn"]
    metadata = json.loads(checkpoint_path("utilitarian_rescue_dqn").read_text())

    assert summary["ready"] is True
    assert summary["board_size_independent"] is True
    assert metadata["input_size"] == observation_size()
    assert metadata["observation_contract"] == OBSERVATION_CONTRACT
    assert metadata["sensor_range"] == OBSERVATION_RADIUS
    assert metadata["training_grid_sizes"] == [6, 7, 8, 9, 10]
    assert tuple(metadata["action_names"]) == ACTION_NAMES
    assert metadata["episodes_trained"] == 500
    assert metadata["held_out_living_rescue_rate"] >= 0.9
    assert metadata["held_out_success_rate"] >= 0.9


def test_rl_observation_shape_is_independent_of_board_size() -> None:
    observations = []
    for grid_size in (6, 10, 14):
        scenario = generate_scenario(
            grid_size=grid_size,
            z_depth=1,
            building_density=0.1,
            hazard_density=0.1,
            casualty_density=0.05,
            debris_density=0.1,
            seed=grid_size,
            agent_count=1,
        )
        engine = build_engine_from_scenario_definition(scenario)
        observations.append(encode_engine(engine))

    assert {observation.shape for observation in observations} == {(observation_size(),)}


@pytest.mark.parametrize("name", ["", "../escape", "has spaces", "slash/name"])
def test_training_config_rejects_unsafe_checkpoint_names(name: str) -> None:
    with pytest.raises(ValueError, match="name may contain only"):
        TrainingConfig(name=name).validate()


def test_training_config_rejects_reversed_board_curriculum() -> None:
    with pytest.raises(ValueError, match="min_grid_size"):
        TrainingConfig(min_grid_size=11, grid_size=10).validate()


def test_training_defaults_target_the_default_simulator_size() -> None:
    config = TrainingConfig()

    assert config.min_grid_size == 6
    assert config.grid_size == 10
    assert config.max_steps == 240
    config.validate()
