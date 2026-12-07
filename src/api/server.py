from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from functools import wraps
from pathlib import Path
from threading import RLock
from typing import Any, ParamSpec, TypeVar

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api.scenarios import seed_dev_scenario
from src.api.serializers import (
    agent_state_from_engine,
    building_state_from_engine,
    casualty_state_from_engine,
    event_to_model,
    grid_cells_from_engine,
    sensor_state_from_engine,
    telemetry_frame_from_engine,
    temporal_constraint_from_engine,
    zones_from_engine,
)
from src.api.state import (
    export_active_scenario,
    get_engine,
    load_engine_from_scenario_file,
    reset_active_scenario,
    reset_engine,
    set_active_scenario,
)
from src.core.actions import EngineAction, EngineActionType
from src.core.engine import SimulationEngine
from src.core.grid import Coordinate, SpatialGrid
from src.rl import TrainingConfig, TrainingManager, backend_status, list_checkpoints
from src.utils.bundled_scenarios import mission_keys, read_mission
from src.utils.generator import generate_scenario
from src.utils.serializer import (
    ScenarioDefinition,
    build_engine_from_scenario_definition,
    serialize_scenario_definition,
)

from .models import (
    ApiEngineActionType,
    GenerateScenarioRequest,
    LoadScenarioFromPathRequest,
    LoadScenarioRequest,
    QueueActionsRequest,
    StateSnapshotModel,
    StepRequest,
    TelemetryFrameModel,
    TrainingStartRequest,
)

app = FastAPI(title="SARSim API")
PACKAGE_ROOT = Path(__file__).resolve().parents[1]
UI_DIR = PACKAGE_ROOT / "ui"
training_manager = TrainingManager()


# Synchronous FastAPI handlers run in a thread pool. Each request must
# finish reading or changing the single live mission before the next one starts.
_mission_lock = RLock()
_P = ParamSpec("_P")
_R = TypeVar("_R")


def _with_mission(fn: Callable[_P, _R]) -> Callable[_P, _R]:
    @wraps(fn)
    def run(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        with _mission_lock:
            return fn(*args, **kwargs)

    return run


_API_TO_ENGINE_ACTION_TYPE = {
    ApiEngineActionType.MOVE_FORWARD: EngineActionType.MOVE_FORWARD,
    ApiEngineActionType.TRIAGE: EngineActionType.TRIAGE,
    ApiEngineActionType.CLEAR_DEBRIS: EngineActionType.CLEAR_DEBRIS,
    ApiEngineActionType.RETRIEVE_BODY: EngineActionType.RETRIEVE_BODY,
    ApiEngineActionType.LOAD_CASUALTY: EngineActionType.LOAD_CASUALTY,
    ApiEngineActionType.UNLOAD_CASUALTY: EngineActionType.UNLOAD_CASUALTY,
    ApiEngineActionType.TRANSFER_CASUALTY: EngineActionType.TRANSFER_CASUALTY,
    ApiEngineActionType.BREACH_ENTRYWAY: EngineActionType.BREACH_ENTRYWAY,
    ApiEngineActionType.ASCEND: EngineActionType.ASCEND,
    ApiEngineActionType.DESCEND: EngineActionType.DESCEND,
    ApiEngineActionType.TURN_LEFT: EngineActionType.TURN_LEFT,
    ApiEngineActionType.TURN_RIGHT: EngineActionType.TURN_RIGHT,
}


@app.get("/health", include_in_schema=False)
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/state", response_model=StateSnapshotModel)
@_with_mission
def get_state() -> StateSnapshotModel:
    engine = get_engine()
    return StateSnapshotModel(
        scenario_name=(
            str(engine.scenario_metadata.get("name") or "Untitled mission")
            if engine.scenario_metadata else None
        ),
        setting=str(engine.scenario_metadata.get("setting", "")),
        rescued_count=engine.rescued_count,
        tick=engine.current_tick,
        temporal_constraint=temporal_constraint_from_engine(engine),
        ended=engine.ended,
        success=engine.success,
        grid_size=engine.grid.N,
        z_levels=engine.grid.Z,
        agents=agent_state_from_engine(engine),
        casualties=casualty_state_from_engine(engine),
        buildings=building_state_from_engine(engine),
        zones=zones_from_engine(engine),
        perception=sensor_state_from_engine(engine),
        grid_cells=grid_cells_from_engine(engine),
        events=[event_to_model(event) for event in engine.events[-200:]],
    )

@app.post("/step", response_model=StateSnapshotModel)
@_with_mission
def step(req: StepRequest) -> StateSnapshotModel:
    engine = get_engine()
    for _ in range(req.ticks):
        if engine.ended:
            break
        engine.tick()
    return get_state()

@app.post("/actions")
@_with_mission
def queue_actions(req: QueueActionsRequest) -> dict[str, str]:
    engine = get_engine()
    if engine.ended:
        raise HTTPException(status_code=409, detail="Scenario has ended")
    for a in req.actions:
        engine_action = EngineAction(
            action_id=a.action_id,
            actor_id=a.actor_id,
            action_type=_API_TO_ENGINE_ACTION_TYPE[a.action_type],
            start_tick=a.start_tick,
            duration=a.duration,
            target_casualty_id=a.target_casualty_id,
            target_coord=Coordinate(
                x=a.target_coord.x,
                y=a.target_coord.y,
                z=a.target_coord.z,
            )
            if a.target_coord is not None
            else None,
        )
        engine.queue_action(engine_action)

    return {"status": "ok"}

@app.websocket("/events/stream")
async def events_stream(ws: WebSocket) -> None:
    with _mission_lock:
        engine = get_engine()
        cursor = engine.event_offset + len(engine.events)
    await ws.accept()
    try:
        while True:
            with _mission_lock:
                current = get_engine()
                if current is not engine:
                    engine = current
                    cursor = engine.event_offset
                # Advance by the slice actually delivered. More events may arrive
                # while sending this batch to a slow client.
                start = max(cursor - engine.event_offset, 0)
                batch = list(engine.events[start:])
                cursor = engine.event_offset + start + len(batch)
            for event in batch:
                await ws.send_json(event_to_model(event).model_dump())
            try:
                message = await asyncio.wait_for(ws.receive(), timeout=0.1)
            except TimeoutError:
                continue
            if message["type"] == "websocket.disconnect":
                return
    except WebSocketDisconnect:
        return


@app.post("/init/dev")
@_with_mission
def init_dev() -> dict[str, str]:
    engine = SimulationEngine(grid=SpatialGrid(N=10, Z=3))
    seed_dev_scenario(engine)
    scenario = serialize_scenario_definition(
        engine,
        metadata={"scenario_id": "dev", "name": "Development scenario"},
        zones=engine.zones,
        scheduled_events=engine.scheduled_events,
        objectives={"temporal_constraint": dict(engine.temporal_constraint or {})},
    )
    set_active_scenario(engine, scenario)
    return {"status": "ok"}


@app.get("/scenarios")
def list_scenarios() -> list[dict[str, str]]:
    """List bundled scenario definitions available to the browser workspace."""
    scenarios: list[dict[str, str]] = []
    for key in mission_keys():
        try:
            payload = read_mission(key)
        except (OSError, ValueError):
            continue
        metadata = payload.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
        raw_name = metadata.get("name")
        raw_description = metadata.get("description")
        perception = payload.get("perception")
        sensor_regime = (
            str(perception.get("regime", "FULL"))
            if isinstance(perception, dict)
            else "FULL"
        )
        scenarios.append(
            {
                "name": str(raw_name) if raw_name else Path(key).stem.replace("_", " ").title(),
                "path": key,
                "description": str(raw_description) if raw_description else "",
                "sensor_regime": sensor_regime,
            }
        )
    return scenarios


@app.get("/training/backend")
def training_backend() -> dict[str, object]:
    """Return MLX/Metal availability for the RL training workspace."""
    return backend_status()


@app.get("/training/status")
def training_status() -> dict[str, object]:
    return training_manager.status()


@app.post("/training/start")
def start_training(req: TrainingStartRequest) -> dict[str, object]:
    config = TrainingConfig(
        algorithm=req.algorithm,
        name=req.name,
        episodes=req.episodes,
        max_steps=req.max_steps,
        grid_size=req.grid_size,
        min_grid_size=req.min_grid_size,
        seed=req.seed,
        hidden_size=req.hidden_size,
        batch_size=req.batch_size,
        learning_rate=req.learning_rate,
    )
    try:
        return training_manager.start(config)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/training/stop")
def stop_training() -> dict[str, object]:
    return training_manager.stop()


@app.get("/agents")
def trained_agents() -> list[dict[str, object]]:
    return list_checkpoints()


@app.post("/agents/{name}/activate")
def activate_trained_agent(name: str) -> dict[str, Any]:
    try:
        return training_manager.activate(name)
    except (OSError, RuntimeError, ValueError, KeyError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=422, detail=f"Cannot load agent: {exc}") from exc


@app.post("/agents/step")
@_with_mission
def step_trained_agent() -> dict[str, object]:
    engine = get_engine()
    if engine.ended:
        raise HTTPException(status_code=409, detail="Scenario has ended")
    try:
        return training_manager.step_active(engine)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/scenario/generate")
def generate_authored_scenario(req: GenerateScenarioRequest) -> ScenarioDefinition:
    """Generate a deterministic scenario with verified rescue reachability."""
    try:
        return generate_scenario(
            grid_size=req.grid_size,
            z_depth=req.z_depth,
            building_density=req.building_density,
            hazard_density=req.hazard_density,
            casualty_density=req.casualty_density,
            debris_density=req.debris_density,
            seed=req.seed,
            agent_count=req.agent_count,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/scenario/load")
@_with_mission
def load_scenario(req: LoadScenarioRequest) -> dict[str, str]:
    candidate = _build_scenario(req.scenario)
    set_active_scenario(candidate, req.scenario)
    return {"status": "ok"}


@app.post("/scenario/validate")
def validate_scenario(req: LoadScenarioRequest) -> dict[str, int | str]:
    """Validate an authored scenario without changing the active simulation."""
    candidate = _build_scenario(req.scenario)
    return {
        "status": "ok",
        "agents": len(candidate.agents),
        "casualties": len(candidate.casualties),
        "buildings": len(candidate.buildings),
        "zones": len(candidate.zones),
    }


@app.get("/scenario/current")
@_with_mission
def current_scenario() -> dict[str, object]:
    """Export the active simulation as an editable scenario definition."""
    return export_active_scenario()


@app.post("/scenario/load-from-path")
@_with_mission
def load_scenario_from_path(req: LoadScenarioFromPathRequest) -> dict[str, str]:
    try:
        load_engine_from_scenario_file(req.filepath)
    except (IndexError, KeyError, OverflowError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid scenario: {exc}") from exc
    return {"status": "ok"}


@app.post("/scenario/reset")
@_with_mission
def reset_scenario() -> dict[str, str]:
    """Restore the active scenario to the exact state in which it was loaded."""
    try:
        reset_active_scenario()
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "ok"}


def _build_scenario(scenario: ScenarioDefinition) -> SimulationEngine:
    try:
        return build_engine_from_scenario_definition(scenario)
    except (IndexError, KeyError, OverflowError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=f"Invalid scenario: {exc}") from exc


@app.get("/telemetry", response_model=list[TelemetryFrameModel])
@_with_mission
def get_telemetry() -> list[TelemetryFrameModel]:
    engine = get_engine()
    return [
        telemetry_frame_from_engine(engine, agent_id)
        for agent_id in engine.agents
    ]


@app.post("/reset")
@_with_mission
def reset() -> dict[str, str]:
    """Reset the simulation and clear all state and events."""
    reset_engine()
    return {"status": "ok"}


@app.get("/", response_class=FileResponse, include_in_schema=False)
def root() -> FileResponse:
    """Serve the dependency-free browser workspace from the API process."""
    return FileResponse(UI_DIR / "index.html")


app.mount("/ui", StaticFiles(directory=UI_DIR), name="ui")
