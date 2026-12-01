from __future__ import annotations

from math import isfinite
from typing import Any

from src.core.agents import Agent, AgentClass, Orientation
from src.core.buildings import Building, BuildingCell
from src.core.casualties import Casualty, LivingState, TriageState
from src.core.engine import SimulationEngine
from src.core.events import Event, EventType
from src.core.grid import Coordinate, SpatialGrid
from src.core.perception import SensorConfig, SensorRegime
from src.core.sensors import AgentBeliefCell, AgentBeliefState
from src.core.types import CellStatus, DamageStatus, TransportStatus

SerializedState = dict[str, Any]
ScenarioDefinition = dict[str, Any]


def serialize_engine_state(engine: SimulationEngine) -> SerializedState:
    """Serialize the current engine state into a JSON-friendly dictionary."""
    return {
        "grid": {
            "N": engine.grid.N,
            "Z": engine.grid.Z,
            "cells": [
                {
                    "x": x,
                    "y": y,
                    "z": z,
                    "status": int(engine.grid.status_grid[x, y, z]),
                    "smoke_density": float(engine.grid.smoke_grid[x, y, z]),
                }
                for x in range(engine.grid.N)
                for y in range(engine.grid.N)
                for z in range(engine.grid.Z)
                if int(engine.grid.status_grid[x, y, z]) != int(CellStatus.UNOCCUPIED)
                or float(engine.grid.smoke_grid[x, y, z]) != 0.0
            ],
        },
        "scenario_metadata": dict(engine.scenario_metadata),
        "tick": engine.current_tick,
        "agents": [
            {
                "id": agent.id,
                "coord": _serialize_coordinate(agent.coord),
                "orientation": agent.orientation.name,
                "agent_class": agent.agent_class.name,
                "busy_ticks_remaining": agent.busy_ticks_remaining,
                "last_error": agent.last_error,
                "damage_status": agent.damage_status.value if agent.damage_status is not None else None,
                "payload_casualty_id": agent.payload.id if agent.payload is not None else None,
            }
            for agent in engine.agents.values()
        ],
        "casualties": [
            {
                "id": casualty.id,
                "coord": _serialize_coordinate(casualty.coord),
                "health": casualty.health,
                "decay_rate": casualty.decay_rate,
                "is_covered": casualty.is_covered,
                "triage_state": casualty.triage_state.name,
                "transport_status": _enum_or_value(casualty.transport_status),
                "living_state": casualty.living_state.name,
            }
            for casualty in engine.casualties.values()
        ],
        "buildings": [
            {
                "id": building.id,
                "cells": [
                    {
                        "coord": _serialize_coordinate(cell.coord),
                        "integrity": cell.integrity,
                        "collapsed": cell.collapsed,
                    }
                    for cell in building.cells.values()
                ],
            }
            for building in engine.buildings.values()
        ],
        "events": [
            {
                "tick": event.tick,
                "event_type": event.event_type.name,
                "message": event.message,
                "actor_id": event.actor_id,
                "payload": event.payload,
            }
            for event in engine.events
        ],
        "scheduled_events": list(engine.scheduled_events),
        "zones": list(engine.zones),
        "hospital_casualty_ids_by_zone": dict(engine.hospital_casualty_ids_by_zone),
        "rescued_casualty_ids": sorted(engine.rescued_casualty_ids),
        "temporal_constraint": engine.temporal_constraint,
        "ended": engine.ended,
        "success": engine.success,
        "perception": _serialize_sensor_config(engine.sensor_config),
        "agent_beliefs": {
            agent_id: {
                "cells": [
                    {
                        "coord": _serialize_coordinate(cell.coord),
                        "last_update_tick": cell.last_update_tick,
                        "last_seen_tick": cell.last_seen_tick,
                        "ever_observed": cell.ever_observed,
                        "currently_visible": cell.currently_visible,
                        "last_known_cell_status": (
                            cell.last_known_cell_status.name
                            if cell.last_known_cell_status is not None
                            else None
                        ),
                        "last_known_smoke_density": cell.last_known_smoke_density,
                        "last_known_has_casualty": cell.last_known_has_casualty,
                        "obscured_by_smoke": cell.obscured_by_smoke,
                    }
                    for cell in belief.cells.values()
                ]
            }
            for agent_id, belief in engine.agent_beliefs.items()
        },
        "telemetry_log": list(engine.telemetry_log),
    }


def deserialize_engine_state(data: SerializedState) -> SimulationEngine:
    """Deserialize a JSON-friendly dictionary into a SimulationEngine."""
    grid_data = data["grid"]
    grid = SpatialGrid(N=grid_data["N"], Z=grid_data["Z"])

    for cell in grid_data.get("cells", []):
        coord = _deserialize_coordinate(cell["x"], cell["y"], cell["z"])
        grid.set_cell_status(coord, CellStatus(cell["status"]))
        grid.set_smoke_density(coord, float(cell["smoke_density"]))

    engine = SimulationEngine(grid=grid)
    engine.sensor_config = _deserialize_sensor_config(data.get("perception", {}))
    engine.scenario_metadata = dict(data.get("scenario_metadata", {}))
    engine.current_tick = int(data.get("tick", 0))

    casualties_by_id: dict[str, Casualty] = {}
    for casualty_data in data.get("casualties", []):
        casualty = Casualty(
            id=casualty_data["id"],
            coord=_deserialize_coordinate_from_dict(casualty_data["coord"]),
            health=float(casualty_data["health"]),
            decay_rate=float(casualty_data["decay_rate"]),
            is_covered=bool(casualty_data["is_covered"]),
            triage_state=TriageState[casualty_data["triage_state"]],
            transport_status=TransportStatus(casualty_data["transport_status"]),
            living_state=LivingState[casualty_data["living_state"]],
        )
        engine.add_casualty(casualty)
        casualties_by_id[casualty.id] = casualty

    for agent_data in data.get("agents", []):
        payload_casualty_id = agent_data.get("payload_casualty_id")
        payload = casualties_by_id.get(payload_casualty_id) if payload_casualty_id is not None else None
        damage_status = agent_data.get("damage_status")
        agent = Agent(
            id=agent_data["id"],
            coord=_deserialize_coordinate_from_dict(agent_data["coord"]),
            orientation=Orientation[agent_data["orientation"]],
            agent_class=AgentClass[agent_data["agent_class"]],
            busy_ticks_remaining=int(agent_data.get("busy_ticks_remaining", 0)),
            last_error=agent_data.get("last_error"),
            damage_status=DamageStatus(damage_status) if damage_status is not None else None,
            payload=payload,
        )
        engine.add_agent(agent)

    for building_data in data.get("buildings", []):
        cells: dict[tuple[int, int, int], BuildingCell] = {}
        for cell_data in building_data.get("cells", []):
            coord = _deserialize_coordinate_from_dict(cell_data["coord"])
            cell = BuildingCell(
                coord=coord,
                integrity=float(cell_data["integrity"]),
                collapsed=bool(cell_data["collapsed"]),
            )
            cells[(coord.x, coord.y, coord.z)] = cell
        engine.add_building(Building(id=building_data["id"], cells=cells))

    engine.events = [
        Event(
            tick=int(event_data["tick"]),
            event_type=EventType[event_data["event_type"]],
            message=event_data["message"],
            actor_id=event_data.get("actor_id"),
            payload=event_data.get("payload"),
        )
        for event_data in data.get("events", [])
    ]
    engine.scheduled_events = list(data.get("scheduled_events", []))
    engine.zones = list(data.get("zones", []))
    engine.hospital_casualty_ids_by_zone = {
        str(zone_id): [str(casualty_id) for casualty_id in casualty_ids]
        for zone_id, casualty_ids in data.get("hospital_casualty_ids_by_zone", {}).items()
    }
    engine.rescued_casualty_ids = {
        str(casualty_id)
        for casualty_id in data.get(
            "rescued_casualty_ids",
            [casualty_id for roster in engine.hospital_casualty_ids_by_zone.values() for casualty_id in roster],
        )
    }
    engine.temporal_constraint = data.get("temporal_constraint")
    engine.ended = bool(data.get("ended", False))
    engine.success = data.get("success")

    for agent_id, belief_data in data.get("agent_beliefs", {}).items():
        belief_state = AgentBeliefState(agent_id=agent_id)
        for cell_data in belief_data.get("cells", []):
            coord = _deserialize_coordinate_from_dict(cell_data["coord"])
            belief_state.cells[(coord.x, coord.y, coord.z)] = AgentBeliefCell(
                coord=coord,
                last_update_tick=int(cell_data["last_update_tick"]),
                last_seen_tick=(
                    int(cell_data["last_seen_tick"])
                    if cell_data.get("last_seen_tick") is not None
                    else None
                ),
                ever_observed=bool(cell_data["ever_observed"]),
                currently_visible=bool(cell_data["currently_visible"]),
                last_known_cell_status=(
                    CellStatus[cell_data["last_known_cell_status"]]
                    if cell_data.get("last_known_cell_status") is not None
                    else None
                ),
                last_known_smoke_density=cell_data.get("last_known_smoke_density"),
                last_known_has_casualty=cell_data.get("last_known_has_casualty"),
                obscured_by_smoke=bool(cell_data.get("obscured_by_smoke", False)),
            )
        engine.agent_beliefs[agent_id] = belief_state

    engine.telemetry_log = list(data.get("telemetry_log", []))

    return engine


def serialize_scenario_definition(
    engine: SimulationEngine,
    *,
    metadata: dict[str, Any] | None = None,
    zones: list[dict[str, Any]] | None = None,
    scheduled_events: list[dict[str, Any]] | None = None,
    objectives: dict[str, Any] | None = None,
    evaluation: dict[str, Any] | None = None,
) -> ScenarioDefinition:
    """Serialize an engine into a research-grade scenario definition."""
    return {
        "schema_version": "1.0",
        "metadata": dict(engine.scenario_metadata) if metadata is None else metadata,
        "grid": {
            "N": engine.grid.N,
            "Z": engine.grid.Z,
            "cells": [
                {
                    "coord": _serialize_coordinate(Coordinate(x=x, y=y, z=z)),
                    "status": CellStatus(int(engine.grid.status_grid[x, y, z])).name,
                }
                for x in range(engine.grid.N)
                for y in range(engine.grid.N)
                for z in range(engine.grid.Z)
                if int(engine.grid.status_grid[x, y, z]) != int(CellStatus.UNOCCUPIED)
            ],
            "smoke": [
                {
                    "coord": _serialize_coordinate(Coordinate(x=x, y=y, z=z)),
                    "density": float(engine.grid.smoke_grid[x, y, z]),
                }
                for x in range(engine.grid.N)
                for y in range(engine.grid.N)
                for z in range(engine.grid.Z)
                if float(engine.grid.smoke_grid[x, y, z]) != 0.0
            ],
        },
        "agents": [
            {
                "id": agent.id,
                "coord": _serialize_coordinate(agent.coord),
                "orientation": agent.orientation.name,
                "agent_class": agent.agent_class.name,
                "busy_ticks_remaining": agent.busy_ticks_remaining,
                "damage_status": agent.damage_status.value if agent.damage_status is not None else None,
                "payload_casualty_id": agent.payload.id if agent.payload is not None else None,
            }
            for agent in engine.agents.values()
        ],
        "casualties": [
            {
                "id": casualty.id,
                "coord": _serialize_coordinate(casualty.coord),
                "health": casualty.health,
                "decay_rate": casualty.decay_rate,
                "is_covered": casualty.is_covered,
                "triage_state": casualty.triage_state.name,
                "transport_status": _enum_or_value(casualty.transport_status),
                "living_state": casualty.living_state.name,
            }
            for casualty in engine.casualties.values()
        ],
        "buildings": [
            {
                "id": building.id,
                "cells": [
                    {
                        "coord": _serialize_coordinate(cell.coord),
                        "integrity": cell.integrity,
                        "collapsed": cell.collapsed,
                    }
                    for cell in building.cells.values()
                ],
            }
            for building in engine.buildings.values()
        ],
        "zones": zones or [],
        "scheduled_events": scheduled_events or [],
        "objectives": objectives or {},
        "evaluation": evaluation or {},
        "perception": _serialize_sensor_config(engine.sensor_config),
    }


def deserialize_scenario_definition(data: ScenarioDefinition) -> dict[str, Any]:
    """Normalize a scenario definition into a validated in-memory dictionary."""
    if not isinstance(data, dict) or not isinstance(data.get("grid"), dict):
        raise TypeError("scenario.grid must be an object")
    grid = data["grid"]
    for key, maximum in (("N", 50), ("Z", 10)):
        value = grid.get(key)
        if type(value) is not int or not 1 <= value <= maximum:
            raise ValueError(f"grid.{key} must be an integer between 1 and {maximum}")
    for field in ("metadata", "objectives", "evaluation"):
        if not isinstance(data.get(field, {}), dict):
            raise TypeError(f"{field} must be an object")
    for owner, key in [
        (grid, "cells"), (grid, "smoke"),
        *((data, field) for field in ("agents", "casualties", "buildings", "zones", "scheduled_events")),
    ]:
        entries = owner.get(key, [])
        if not isinstance(entries, list) or not all(isinstance(item, dict) for item in entries):
            raise ValueError(f"{key} must be an array of objects")
    objectives = dict(data.get("objectives", {}))
    constraint = objectives.get("temporal_constraint")
    if constraint is not None:
        if not isinstance(constraint, dict) or constraint.get("type") not in ("rescue_count", "living_rescue_count"):
            raise ValueError("objectives.temporal_constraint must have type 'rescue_count' or 'living_rescue_count'")
        target_count = constraint.get("target_count")
        deadline_cycles = constraint.get("deadline_cycles")
        if (
            isinstance(target_count, bool)
            or not isinstance(target_count, int)
            or isinstance(deadline_cycles, bool)
            or not isinstance(deadline_cycles, int)
        ):
            raise ValueError("rescue_count constraint requires integer target_count and deadline_cycles")
        if target_count < 1 or deadline_cycles < 1:
            raise ValueError("target_count and deadline_cycles must be positive integers")
        objectives["temporal_constraint"] = {
            "type": constraint["type"],
            "target_count": target_count,
            "deadline_cycles": deadline_cycles,
        }

    return {
        "schema_version": data.get("schema_version", "1.0"),
        "metadata": dict(data.get("metadata", {})),
        "grid": {
            "N": int(data["grid"]["N"]),
            "Z": int(data["grid"]["Z"]),
            "cells": list(data["grid"].get("cells", [])),
            "smoke": list(data["grid"].get("smoke", [])),
        },
        "agents": list(data.get("agents", [])),
        "casualties": list(data.get("casualties", [])),
        "buildings": list(data.get("buildings", [])),
        "zones": list(data.get("zones", [])),
        "scheduled_events": list(data.get("scheduled_events", [])),
        "objectives": objectives,
        "evaluation": dict(data.get("evaluation", {})),
        "perception": _serialize_sensor_config(
            _deserialize_sensor_config(data.get("perception", {}))
        ),
    }


def build_engine_from_scenario_definition(data: ScenarioDefinition) -> SimulationEngine:
    """Build a SimulationEngine from a scenario definition."""
    scenario = deserialize_scenario_definition(data)
    grid_data = scenario["grid"]
    grid = SpatialGrid(N=grid_data["N"], Z=grid_data["Z"])

    def checked_coord(raw: dict[str, int]) -> Coordinate:
        if not isinstance(raw, dict) or any(type(raw.get(k)) is not int for k in ("x", "y", "z")):
            raise ValueError("Coordinates must contain integer x, y and z")
        coord = _deserialize_coordinate_from_dict(raw)
        if not grid.is_in_bounds(coord):
            raise ValueError(f"Coordinate outside the grid: {coord}")
        return coord

    for kind in ("agents", "casualties", "buildings", "zones"):
        ids: set[str] = set()
        for item in scenario[kind]:
            identifier = item.get("id")
            if not isinstance(identifier, str) or not identifier.strip() or identifier in ids:
                raise ValueError(f"{kind} require unique, non-empty string IDs")
            ids.add(identifier)
    for zone in scenario["zones"]:
        if not isinstance(zone.get("cells"), list):
            raise TypeError("Zone cells must be an array")
        for zone_coord in zone["cells"]:
            checked_coord(zone_coord)
        if not isinstance(zone.get("labels", []), list):
            raise TypeError("Zone labels must be a list")
    for event in scenario["scheduled_events"]:
        if type(event.get("tick")) is not int or event["tick"] < 1:
            raise ValueError("Scheduled event tick must be a positive integer")
        if event.get("event_type") in ("SMOKE_INCREASE", "SET_CELL_STATUS"):
            payload = event.get("payload")
            if not isinstance(payload, dict):
                raise ValueError("Scheduled event payload must be an object")
            checked_coord(payload["coord"])
            if event["event_type"] == "SMOKE_INCREASE":
                _checked_number(payload["density"], "smoke density", 0, 1)
            else:
                CellStatus[payload["status"]]

    for cell in grid_data["cells"]:
        coord = checked_coord(cell["coord"])
        grid.set_cell_status(coord, CellStatus[cell["status"]])

    for smoke in grid_data["smoke"]:
        coord = checked_coord(smoke["coord"])
        grid.set_smoke_density(coord, _checked_number(smoke["density"], "smoke density", 0, 1))

    engine = SimulationEngine(grid=grid)
    engine.scenario_metadata = scenario["metadata"]
    engine.sensor_config = _deserialize_sensor_config(scenario["perception"])

    casualties_by_id: dict[str, Casualty] = {}
    for casualty_data in scenario["casualties"]:
        casualty = Casualty(
            id=casualty_data["id"],
            coord=checked_coord(casualty_data["coord"]),
            health=_checked_number(casualty_data["health"], "health", 0, 100),
            decay_rate=_checked_number(casualty_data["decay_rate"], "decay rate", 0),
            is_covered=bool(casualty_data["is_covered"]),
            triage_state=TriageState[casualty_data["triage_state"]],
            transport_status=TransportStatus(casualty_data["transport_status"]),
            living_state=LivingState[casualty_data["living_state"]],
        )
        engine.add_casualty(casualty)
        casualties_by_id[casualty.id] = casualty

    carried: set[str] = set()
    for agent_data in scenario["agents"]:
        payload_id = agent_data.get("payload_casualty_id")
        payload = None
        coord = checked_coord(agent_data["coord"])
        if payload_id is not None:
            payload = casualties_by_id.get(payload_id)
            if payload is None or payload.transport_status != TransportStatus.LOADED:
                raise ValueError("A carrier payload must reference a loaded casualty")
            if payload_id in carried or payload.coord != coord:
                raise ValueError("A loaded casualty must have one carrier at its location")
            carried.add(payload_id)
        damage_status = agent_data.get("damage_status")
        agent = Agent(
            id=agent_data["id"],
            coord=coord,
            orientation=Orientation[agent_data["orientation"]],
            agent_class=AgentClass[agent_data["agent_class"]],
            busy_ticks_remaining=int(agent_data.get("busy_ticks_remaining", 0)),
            damage_status=DamageStatus(damage_status) if damage_status is not None else None,
            payload=payload,
        )
        engine.add_agent(agent)

    if any(c.transport_status == TransportStatus.LOADED and c.id not in carried
           for c in casualties_by_id.values()):
        raise ValueError("A loaded casualty must have a carrier")

    for building_data in scenario["buildings"]:
        if not isinstance(building_data.get("cells"), list):
            raise TypeError("Building cells must be an array")
        cells: dict[tuple[int, int, int], BuildingCell] = {}
        for cell_data in building_data.get("cells", []):
            coord = checked_coord(cell_data["coord"])
            cell = BuildingCell(
                coord=coord,
                integrity=_checked_number(cell_data["integrity"], "building integrity", 0, 1),
                collapsed=bool(cell_data["collapsed"]),
            )
            cells[(coord.x, coord.y, coord.z)] = cell
        engine.add_building(Building(id=building_data["id"], cells=cells))

    engine.scheduled_events = list(scenario["scheduled_events"])
    engine.zones = list(scenario.get("zones", []))
    engine.temporal_constraint = scenario["objectives"].get("temporal_constraint")
    return engine


def _checked_number(value: object, name: str, minimum: float, maximum: float = float("inf")) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not minimum <= value <= maximum or not isfinite(value)):
        raise ValueError(f"Invalid {name}")
    return float(value)


def _serialize_coordinate(coord: Coordinate) -> dict[str, int]:
    return {"x": coord.x, "y": coord.y, "z": coord.z}


def _deserialize_coordinate(x: int, y: int, z: int) -> Coordinate:
    return Coordinate(x=int(x), y=int(y), z=int(z))


def _deserialize_coordinate_from_dict(data: dict[str, int]) -> Coordinate:
    return _deserialize_coordinate(data["x"], data["y"], data["z"])


def _serialize_sensor_config(config: SensorConfig) -> dict[str, object]:
    return {
        "regime": config.regime.value,
        "range": config.max_range,
        "cone_angle_degrees": config.cone_angle_degrees,
        "uav_downward_range": config.uav_downward_range,
    }


def _deserialize_sensor_config(raw: object) -> SensorConfig:
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise TypeError("perception must be an object")
    try:
        regime = SensorRegime(str(raw.get("regime", SensorRegime.FULL.value)))
    except ValueError as exc:
        choices = ", ".join(regime.value for regime in SensorRegime)
        raise ValueError(f"perception.regime must be one of: {choices}") from exc
    max_range = raw.get("range", 4)
    angle = raw.get("cone_angle_degrees", 90.0)
    if isinstance(max_range, bool) or not isinstance(max_range, int) or not 1 <= max_range <= 50:
        raise ValueError("perception.range must be an integer between 1 and 50")
    if isinstance(angle, bool) or not isinstance(angle, (int, float)) or not 0 < angle <= 360:
        raise ValueError("perception.cone_angle_degrees must be in (0, 360]")
    return SensorConfig(
        regime=regime,
        max_range=max_range,
        cone_angle_degrees=float(angle),
        uav_downward_range=raw.get("uav_downward_range", 1),
    )


def _enum_or_value(value: object) -> object:
    return value.value if hasattr(value, "value") else value
