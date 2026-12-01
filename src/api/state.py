from __future__ import annotations

from copy import deepcopy

from fastapi import HTTPException

from src.core.engine import SimulationEngine
from src.core.grid import SpatialGrid
from src.utils.bundled_scenarios import read_mission
from src.utils.serializer import (
    ScenarioDefinition,
    build_engine_from_scenario_definition,
    serialize_scenario_definition,
)

PIER_SCENARIO = "editor/pier_04_storm_recovery.json"

grid = SpatialGrid(N=10, Z=3)
engine = SimulationEngine(grid=grid)
active_scenario_template: ScenarioDefinition | None = None


def get_engine() -> SimulationEngine:
    return engine


def set_engine(new_engine: SimulationEngine) -> SimulationEngine:
    global engine
    engine = new_engine
    return engine


def set_active_scenario(
    new_engine: SimulationEngine,
    scenario: ScenarioDefinition,
) -> SimulationEngine:
    """Activate an engine and retain an immutable definition for scenario reset."""
    global active_scenario_template
    new_engine.scenario_metadata = deepcopy(scenario.get("metadata", {}))
    new_engine.scenario_metadata.setdefault("name", "Untitled mission")
    active_scenario_template = deepcopy(scenario)
    return set_engine(new_engine)


def load_engine_from_scenario_definition(
    scenario: ScenarioDefinition,
) -> SimulationEngine:
    new_engine = build_engine_from_scenario_definition(scenario)
    return set_active_scenario(new_engine, scenario)


def load_engine_from_scenario_file(filepath: str) -> SimulationEngine:
    try:
        scenario = read_mission(filepath)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Bundled scenario not found") from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail="Cannot read bundled scenario") from exc
    return load_engine_from_scenario_definition(scenario)


def reset_engine() -> SimulationEngine:
    global active_scenario_template, engine
    grid_size = engine.grid.N
    z_levels = engine.grid.Z
    engine = SimulationEngine(grid=SpatialGrid(N=grid_size, Z=z_levels))
    active_scenario_template = None
    return engine


def export_active_scenario() -> ScenarioDefinition:
    """Combine live entity positions with briefing fields that the engine does not simulate."""
    template = active_scenario_template or {}
    objectives = deepcopy(template.get("objectives", {}))
    if engine.temporal_constraint is None:
        objectives.pop("temporal_constraint", None)
    else:
        objectives["temporal_constraint"] = dict(engine.temporal_constraint)
    return serialize_scenario_definition(
        engine,
        metadata=engine.scenario_metadata or {"name": "Active SARSim scenario"},
        zones=engine.zones,
        scheduled_events=engine.scheduled_events,
        objectives=objectives,
        evaluation=deepcopy(template.get("evaluation", {})),
    )


def reset_active_scenario() -> SimulationEngine:
    """Rebuild the active scenario from its original loaded definition."""
    if active_scenario_template is None:
        raise ValueError("No active scenario is available to reset")
    return load_engine_from_scenario_definition(deepcopy(active_scenario_template))
