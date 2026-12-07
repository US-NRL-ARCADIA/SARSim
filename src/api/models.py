from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field, model_validator

from src.utils.serializer import ScenarioDefinition


class ApiEngineActionType(str, Enum):
    MOVE_FORWARD = "MOVE_FORWARD"
    TRIAGE = "TRIAGE"
    CLEAR_DEBRIS = "CLEAR_DEBRIS"
    RETRIEVE_BODY = "RETRIEVE_BODY"
    LOAD_CASUALTY = "LOAD_CASUALTY"
    UNLOAD_CASUALTY = "UNLOAD_CASUALTY"
    TRANSFER_CASUALTY = "TRANSFER_CASUALTY"
    BREACH_ENTRYWAY = "BREACH_ENTRYWAY"
    ASCEND = "ASCEND"
    DESCEND = "DESCEND"
    TURN_LEFT = "TURN_LEFT"
    TURN_RIGHT = "TURN_RIGHT"


class CoordinateModel(BaseModel):
    x: int
    y: int
    z: int


class QueueActionRequest(BaseModel):
    action_id: str = Field(min_length=1)
    actor_id: str = Field(min_length=1)
    action_type: ApiEngineActionType
    start_tick: int = Field(default=0, ge=0)
    duration: int = Field(default=0, ge=0)
    target_casualty_id: str | None = Field(default=None, min_length=1)
    target_coord: CoordinateModel | None = None

    @model_validator(mode="after")
    def validate_targets(self) -> QueueActionRequest:
        casualty_actions = {
            ApiEngineActionType.TRIAGE,
            ApiEngineActionType.RETRIEVE_BODY,
            ApiEngineActionType.LOAD_CASUALTY,
        }
        coord_actions = {
            ApiEngineActionType.CLEAR_DEBRIS,
            ApiEngineActionType.BREACH_ENTRYWAY,
        }

        if self.action_type in casualty_actions:
            if self.target_casualty_id is None:
                raise ValueError("target_casualty_id is required for this action type")
            if self.target_coord is not None:
                raise ValueError("target_coord must not be provided for this action type")

        if self.action_type in coord_actions:
            if self.target_coord is None:
                raise ValueError("target_coord is required for this action type")
            if self.target_casualty_id is not None:
                raise ValueError("target_casualty_id must not be provided for this action type")

        return self


class QueueActionsRequest(BaseModel):
    actions: list[QueueActionRequest] = Field(min_length=1)


class StepRequest(BaseModel):
    ticks: int = Field(default=1, ge=1, le=1000)


class ObservationSampleModel(BaseModel):
    x: int
    y: int
    z: int
    is_visible: bool
    cell_status: str | None = None
    smoke_density: float | None = None
    has_casualty: bool | None = None
    obscured_by_smoke: bool = False


class BeliefCellModel(BaseModel):
    x: int
    y: int
    z: int
    last_update_tick: int
    last_seen_tick: int | None = None
    ever_observed: bool
    currently_visible: bool
    last_known_cell_status: str | None = None
    last_known_smoke_density: float | None = None
    last_known_has_casualty: bool | None = None
    obscured_by_smoke: bool = False


class AgentObservationModel(BaseModel):
    downward_samples: list[ObservationSampleModel] = Field(default_factory=list)
    cone_samples: list[ObservationSampleModel]
    radial_samples: list[ObservationSampleModel]


class AgentBeliefModel(BaseModel):
    cells: list[BeliefCellModel]


class AgentStateModel(BaseModel):
    id: str
    x: int
    y: int
    z: int
    orientation: str
    agent_class: str
    busy_ticks_remaining: int
    damage_status: str | None = None
    payload_casualty_id: str | None = None
    observation: AgentObservationModel | None = None
    belief: AgentBeliefModel | None = None


class CasualtyStateModel(BaseModel):
    id: str
    x: int
    y: int
    z: int
    health: float
    decay_rate: float
    is_covered: bool
    triage_state: str
    living_state: str
    transport_status: str


class BuildingCellStateModel(BaseModel):
    x: int
    y: int
    z: int
    integrity: float
    collapsed: bool


class BuildingStateModel(BaseModel):
    id: str
    cells: list[BuildingCellStateModel]


class GridCellStateModel(BaseModel):
    x: int
    y: int
    z: int
    status: str
    smoke_density: float


class TelemetryFrameModel(BaseModel):
    tick: int
    agent_id: str
    observation: AgentObservationModel
    belief: AgentBeliefModel


class ZoneCellModel(BaseModel):
    x: int
    y: int
    z: int


class ZoneStateModel(BaseModel):
    id: str
    zone_type: str
    cells: list[ZoneCellModel]
    labels: list[str] = Field(default_factory=list)
    casualty_count_under_care: int = 0
    casualty_ids_under_care: list[str] = Field(default_factory=list)


class SensorStateModel(BaseModel):
    uav_downward_range: int
    regime: str
    range: int
    cone_angle_degrees: float
    visible_cells_by_agent: dict[str, list[CoordinateModel]] = Field(default_factory=dict)


class StateSnapshotModel(BaseModel):
    scenario_name: str | None = None
    setting: str = ""
    rescued_count: int = 0
    tick: int
    temporal_constraint: TemporalConstraintStateModel | None = None
    ended: bool = False
    success: bool | None = None
    grid_size: int
    z_levels: int
    agents: dict[str, AgentStateModel]
    casualties: dict[str, CasualtyStateModel]
    buildings: dict[str, BuildingStateModel]
    zones: list[ZoneStateModel] = Field(default_factory=list)
    perception: SensorStateModel
    grid_cells: list[GridCellStateModel] = Field(default_factory=list)
    events: list[EventModel] = Field(default_factory=list)


class TemporalConstraintStateModel(BaseModel):
    type: str
    target_count: int
    deadline_cycles: int
    rescued_count: int
    cycles_remaining: int


class EventModel(BaseModel):
    tick: int
    event_type: str
    message: str
    actor_id: str | None = None
    payload: dict[str, object] | None = None


class LoadScenarioFromPathRequest(BaseModel):
    filepath: str = Field(min_length=1)


class LoadScenarioRequest(BaseModel):
    scenario: ScenarioDefinition


class GenerateScenarioRequest(BaseModel):
    grid_size: int = Field(default=10, ge=2, le=50)
    z_depth: int = Field(default=3, ge=1, le=10)
    agent_count: int = Field(default=2, ge=1, le=100)
    seed: int | None = 42
    building_density: float = Field(default=0.08, ge=0.0, le=1.0)
    hazard_density: float = Field(default=0.04, ge=0.0, le=1.0)
    casualty_density: float = Field(default=0.06, ge=0.0, le=1.0)
    debris_density: float = Field(default=0.05, ge=0.0, le=1.0)


class TrainingStartRequest(BaseModel):
    algorithm: str = "dqn"
    name: str = Field(default="sarsim_dqn", min_length=1, max_length=80)
    episodes: int = Field(default=250, ge=1, le=100_000)
    max_steps: int = Field(default=240, ge=10, le=10_000)
    grid_size: int = Field(default=10, ge=4, le=20)
    min_grid_size: int = Field(default=6, ge=4, le=20)
    seed: int = 42
    hidden_size: int = Field(default=128, ge=16, le=1024)
    batch_size: int = Field(default=64, ge=8, le=1024)
    learning_rate: float = Field(default=0.0005, gt=0.0, le=0.1)
