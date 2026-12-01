"""Resolve public mission keys from authored JSON files or seeded exercise recipes."""
from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from .generator import generate_scenario
from .serializer import ScenarioDefinition
from .team_exercises import pier_search, quay_dispatch

SCENARIO_DIR = Path(__file__).resolve().parents[2] / "editor"


@dataclass(frozen=True)
class BundledMission:
    scenario_id: str
    name: str
    description: str
    seed: int
    z_depth: int
    agent_count: int
    casualty_density: float
    building_density: float
    hazard_density: float
    debris_density: float
    sensor_regime: str
    sensor_range: int
    deadline_cycles: int


MISSIONS = (
    BundledMission(
        "vertical-city-rescue", "Vertical City Mass Rescue",
        "A mixed UGV/UAV team searches a damaged high-rise district while smoke moves through stacked structures and urgent casualties compete for access.",
        seed=81, z_depth=4, agent_count=6, deadline_cycles=260,
        casualty_density=0.08, building_density=0.22, hazard_density=0.1, debris_density=0.12,
        sensor_regime="FOV_CONE", sensor_range=5,
    ),
    BundledMission(
        "transit-hub-collapse", "Transit Hub Progressive Collapse",
        "Responders navigate a smoke-obscured rail interchange with blocked platforms, covered casualties, vertical hazards, and a tightening rescue deadline.",
        seed=122, z_depth=3, agent_count=5, deadline_cycles=240,
        casualty_density=0.07, building_density=0.25, hazard_density=0.14, debris_density=0.15,
        sensor_regime="MINIGRID_3", sensor_range=5,
    ),
    BundledMission(
        "harbor-refinery-emergency", "Harbor Refinery Chain Reaction",
        "A refinery incident creates dense industrial obstacles, spreading smoke, multiple casualty priorities, and separated ground and aerial responders.",
        seed=209, z_depth=3, agent_count=6, deadline_cycles=280,
        casualty_density=0.09, building_density=0.28, hazard_density=0.15, debris_density=0.11,
        sensor_regime="FOV_CONE", sensor_range=4,
    ),
    BundledMission(
        "wildfire-evacuation", "Wildfire Evacuation Corridor",
        "Fast-moving smoke cuts across an evacuation network where responders must choose between exposed casualties and debris-blocked safer routes.",
        seed=314, z_depth=2, agent_count=4, deadline_cycles=220,
        casualty_density=0.08, building_density=0.16, hazard_density=0.18, debris_density=0.14,
        sensor_regime="FOV_CONE", sensor_range=5,
    ),
    BundledMission(
        "hospital-blackout", "Hospital Blackout and Evacuation",
        "A damaged medical campus combines multi-level obstructions, covered patients, limited visibility, and a remote field hospital receiving area.",
        seed=417, z_depth=3, agent_count=5, deadline_cycles=240,
        casualty_density=0.07, building_density=0.24, hazard_density=0.09, debris_density=0.16,
        sensor_regime="MINIGRID_3", sensor_range=4,
    ),
    BundledMission(
        "tunnel-smoke-rescue", "Tunnel Smoke Mass Rescue",
        "A constrained tunnel and service complex forces close-range navigation through smoke, debris, structural barriers, and casualties with mixed urgency.",
        seed=512, z_depth=2, agent_count=4, deadline_cycles=220,
        casualty_density=0.06, building_density=0.2, hazard_density=0.2, debris_density=0.18,
        sensor_regime="MINIGRID_3", sensor_range=5,
    ),
)


def _build_mission(config: BundledMission) -> ScenarioDefinition:
    scenario = generate_scenario(
        grid_size=10,
        z_depth=config.z_depth,
        building_density=config.building_density,
        hazard_density=config.hazard_density,
        casualty_density=config.casualty_density,
        debris_density=config.debris_density,
        seed=config.seed,
        agent_count=config.agent_count,
    )
    metadata = scenario["metadata"]
    metadata.update({
        "scenario_id": config.scenario_id,
        "name": config.name,
        "description": config.description,
        "scenario_family": "10x10-showcase",
    })
    scenario["perception"] = {
        "regime": config.sensor_regime,
        "range": config.sensor_range,
        "cone_angle_degrees": 100,
    }
    scenario["objectives"] = {
        "primary_goals": [
            "rescue every casualty",
            "prioritize casualties with the shortest survival time",
            "maintain routes to field hospital care",
        ],
        "temporal_constraint": {
            "type": "rescue_count",
            "target_count": len(scenario["casualties"]),
            "deadline_cycles": config.deadline_cycles,
        },
    }

    smoke_cells = list(scenario["grid"]["smoke"])
    scenario["scheduled_events"] = [
        {
            "event_id": f"{config.scenario_id}-smoke-{index}",
            "tick": tick,
            "event_type": "SMOKE_INCREASE",
            "payload": {
                "coord": dict(smoke_cells[(index * 7) % len(smoke_cells)]["coord"]),
                "density": density,
            },
        }
        for index, (tick, density) in enumerate(((12, 0.65), (28, 0.85), (45, 1.0)), 1)
    ]
    scenario["evaluation"]["expected_difficulty"] = "hard"
    scenario["evaluation"]["mission_profile"] = {
        "board_size": "10x10",
        "partial_observability": config.sensor_regime,
        "dynamic_hazards": len(scenario["scheduled_events"]),
    }
    return scenario


_RECIPES: dict[str, Callable[[], ScenarioDefinition]] = {
    **{m.scenario_id.replace("-", "_") + ".json": partial(_build_mission, m) for m in MISSIONS},
    "twin_berth_search.json": partial(pier_search, 5),
    "pier_medical_relay.json": partial(pier_search, 5, relay=True),
    "forked_quay_dispatch.json": partial(quay_dispatch, 0),
}


def mission_keys() -> list[str]:
    files = {p.name for p in SCENARIO_DIR.glob("*.json") if not p.is_symlink() and p.is_file()}
    return [f"editor/{name}" for name in sorted(files.union(_RECIPES))]


def read_mission(key: str) -> ScenarioDefinition:
    """Return a fresh definition; only immediate children of editor are public."""
    name = Path(key).name
    if key != f"editor/{name}" or not name.endswith(".json"):
        raise FileNotFoundError(key)
    path = SCENARIO_DIR / name
    if path.is_symlink():
        raise FileNotFoundError(key)
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("grid"), dict):
            raise ValueError("Scenario must contain a grid")
        return data
    if name in _RECIPES:
        return _RECIPES[name]()
    raise FileNotFoundError(key)
