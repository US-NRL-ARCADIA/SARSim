from __future__ import annotations

# MLX currently exposes dynamic layer attributes that strict mypy cannot model.
# mypy: disable-error-code="name-defined,misc,attr-defined"
import json
import random
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, ClassVar

import numpy as np
from numpy.typing import NDArray

from src.core.actions import EngineAction, EngineActionType
from src.core.agents import Agent, AgentClass, Orientation, coordinate_ahead, orientation_delta
from src.core.casualties import LivingState
from src.core.engine import SimulationEngine
from src.core.geometry import are_adjacent
from src.core.grid import Coordinate
from src.core.perception import SensorRegime, perception_filter_for
from src.core.types import CellStatus, TransportStatus

from .team import TEAM_CONTRACT

try:
    import mlx.core as mx
    from mlx import nn
    from mlx import optimizers as optim
except ImportError:  # MLX is intentionally platform-gated in pyproject.toml.
    MLX_AVAILABLE = False
else:
    MLX_AVAILABLE = True


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
BUNDLED_CHECKPOINTS = Path(__file__).resolve().parent / "checkpoints"
AGENTS_DIR = (
    REPOSITORY_ROOT / "agents" if (REPOSITORY_ROOT / "pyproject.toml").is_file()
    else Path.home() / ".sarsim" / "agents"
)
ACTION_NAMES = ("MOVE_FORWARD", "TURN_LEFT", "TURN_RIGHT", "INTERACT", "WAIT")
ACTION_COUNT = len(ACTION_NAMES)
OBSERVATION_CONTRACT = "egocentric-local-v2"
OBSERVATION_RADIUS = 4
OBSERVATION_WIDTH = OBSERVATION_RADIUS * 2 + 1
OBSERVATION_CHANNELS = 10
OBSERVATION_SCALARS = 13


@dataclass(frozen=True)
class CheckpointMetadata:
    name: str
    algorithm: str
    backend: str
    observation_contract: str
    sensor_range: int
    training_grid_sizes: tuple[int, ...]
    board_size_independent: bool
    input_size: int
    hidden_size: int
    action_names: tuple[str, ...]
    episodes_trained: int
    mean_rescued_last_20: float
    mean_reward_last_20: float
    held_out_episodes: int
    held_out_living_rescue_rate: float
    held_out_success_rate: float
    description: str


def backend_status() -> dict[str, object]:
    """Describe the accelerated backend without failing on non-Apple hosts."""
    if not MLX_AVAILABLE:
        return {
            "available": False,
            "backend": "unavailable",
            "device": "MLX requires Apple Silicon; install the platform dependency",
        }
    metal_available = bool(mx.metal.is_available())
    return {
        "available": metal_available,
        "backend": "mlx",
        "device": "Apple Metal GPU" if metal_available else "MLX CPU",
        "version": getattr(mx, "__version__", "unknown"),
    }


def observation_size() -> int:
    """Return the fixed feature count for the board-independent local view."""
    return OBSERVATION_CHANNELS * OBSERVATION_WIDTH * OBSERVATION_WIDTH + OBSERVATION_SCALARS


def legacy_observation_size(grid_size: int) -> int:
    """Feature count used by pre-v2 board-sized checkpoints."""
    return 7 * grid_size * grid_size + 13


def encode_engine(engine: SimulationEngine, agent: Agent | None = None) -> NDArray[np.float32]:
    """Encode a fixed-size, orientation-relative partial observation.

    The encoded shape depends only on the sensor contract, never on the global
    board dimensions. Unknown cells and board edges have explicit channels.
    """
    if agent is None:
        agent = controlled_ugv(engine)
    channels = np.zeros(
        (OBSERVATION_CHANNELS, OBSERVATION_WIDTH, OBSERVATION_WIDTH),
        dtype=np.float32,
    )
    scalars = np.zeros(OBSERVATION_SCALARS, dtype=np.float32)
    if agent is None:
        return np.concatenate((channels.reshape(-1), scalars))

    visible = perception_filter_for(engine.sensor_config).visible_cells(engine, agent)
    casualties_by_coord = {
        casualty.coord: casualty
        for casualty in engine.casualties.values()
        if casualty.id not in engine.rescued_casualty_ids
        and casualty.transport_status is not TransportStatus.LOADED
    }
    hospital_cells = {
        Coordinate(int(cell["x"]), int(cell["y"]), int(cell["z"]))
        for zone in engine.zones
        if zone.get("zone_type") == "FIELD_HOSPITAL"
        for cell in zone.get("cells", [])
    }
    agent_cells = {candidate.coord for candidate in engine.agents.values()}

    for row in range(OBSERVATION_WIDTH):
        for column in range(OBSERVATION_WIDTH):
            coord = _egocentric_coord(agent, row, column)
            if not engine.grid.is_in_bounds(coord):
                channels[1, row, column] = 1.0
                continue
            if coord not in visible:
                continue
            channels[0, row, column] = 1.0
            status = engine.grid.get_cell_status(coord)
            channels[2, row, column] = float(status is CellStatus.PASSABLE)
            channels[3, row, column] = float(status is CellStatus.IMPASSABLE)
            channels[4, row, column] = engine.grid.get_smoke_density(coord)
            casualty = casualties_by_coord.get(coord)
            if casualty is not None:
                channels[5, row, column] = (
                    casualty.health / 100.0
                    if casualty.living_state is LivingState.ALIVE
                    else 0.0
                )
                channels[6, row, column] = float(
                    casualty.living_state is not LivingState.ALIVE
                )
                channels[7, row, column] = float(casualty.is_covered)
            channels[8, row, column] = float(coord in hospital_cells)
            channels[9, row, column] = float(coord in agent_cells)

    total_casualties = len(engine.casualties)
    scalars[0] = float(agent.payload is not None)
    scalars[1] = engine.rescued_count / max(1, total_casualties)
    scalars[2] = (total_casualties - engine.rescued_count) / max(1, total_casualties)
    deadline = int((engine.temporal_constraint or {}).get("deadline_cycles", 0))
    scalars[3] = min(1.0, engine.current_tick / max(1, deadline or 500))
    regime_offset = {
        SensorRegime.FULL: 4,
        SensorRegime.FOV_CONE: 5,
        SensorRegime.MINIGRID_3: 6,
    }[engine.sensor_config.regime]
    scalars[regime_offset] = 1.0
    scalars[7 + heuristic_action(engine)] = 1.0
    scalars[12] = float(interaction_action(engine, agent, "observation-probe") is not None)
    return np.concatenate((channels.reshape(-1), scalars)).astype(np.float32, copy=False)


def _egocentric_coord(agent: Agent, row: int, column: int) -> Coordinate:
    """Map a local cell (forward is up) into world coordinates."""
    forward = orientation_delta(agent.orientation)
    right = (-forward[1], forward[0])
    forward_steps = OBSERVATION_RADIUS - row
    right_steps = column - OBSERVATION_RADIUS
    return Coordinate(
        x=agent.coord.x + forward[0] * forward_steps + right[0] * right_steps,
        y=agent.coord.y + forward[1] * forward_steps + right[1] * right_steps,
        z=agent.coord.z,
    )


def encode_legacy_engine(
    engine: SimulationEngine,
    agent: Agent | None = None,
) -> NDArray[np.float32]:
    """Retain read compatibility for user-created global-grid-v1 checkpoints."""
    size = engine.grid.N
    if agent is None:
        agent = controlled_ugv(engine)
    status = engine.grid.status_grid[:, :, 0].astype(np.float32).T / 2.0
    smoke = engine.grid.smoke_grid[:, :, 0].astype(np.float32).T
    agent_map = np.zeros((size, size), dtype=np.float32)
    casualty_health = np.zeros((size, size), dtype=np.float32)
    casualty_decay = np.zeros((size, size), dtype=np.float32)
    casualty_covered = np.zeros((size, size), dtype=np.float32)
    hospital = np.zeros((size, size), dtype=np.float32)
    if agent is not None and agent.coord.z == 0:
        agent_map[agent.coord.y, agent.coord.x] = 1.0
    for casualty in engine.casualties.values():
        if casualty.coord.z != 0 or casualty.id in engine.rescued_casualty_ids:
            continue
        y, x = casualty.coord.y, casualty.coord.x
        alive = casualty.living_state is LivingState.ALIVE
        casualty_health[y, x] = casualty.health / 100.0 if alive else -1.0
        casualty_decay[y, x] = min(float(casualty.decay_rate), 1.0)
        casualty_covered[y, x] = float(casualty.is_covered)
    for zone in engine.zones:
        if zone.get("zone_type") != "FIELD_HOSPITAL":
            continue
        for cell in zone.get("cells", []):
            if int(cell["z"]) == 0:
                hospital[int(cell["y"]), int(cell["x"])] = 1.0
    orientation = np.zeros(4, dtype=np.float32)
    scalars = np.zeros(13, dtype=np.float32)
    if agent is not None:
        scalars[0] = agent.coord.x / max(1, size - 1)
        scalars[1] = agent.coord.y / max(1, size - 1)
        scalars[2] = float(agent.payload is not None)
        orientation[list(Orientation).index(agent.orientation)] = 1.0
    scalars[3:7] = orientation
    scalars[7] = engine.rescued_count / max(1, len(engine.casualties))
    scalars[8 + heuristic_action(engine)] = 1.0
    maps = (
        status,
        smoke,
        agent_map,
        casualty_health,
        casualty_decay,
        casualty_covered,
        hospital,
    )
    return np.concatenate([*(channel.reshape(-1) for channel in maps), scalars]).astype(
        np.float32,
        copy=False,
    )


def controlled_ugv(engine: SimulationEngine) -> Agent | None:
    return next(
        (
            engine.agents[agent_id]
            for agent_id in sorted(engine.agents)
            if engine.agents[agent_id].agent_class is AgentClass.UGV
        ),
        None,
    )


if MLX_AVAILABLE:

    class QNetwork(nn.Module):
        def __init__(self, input_size: int, hidden_size: int, action_count: int) -> None:
            super().__init__()
            self.layers = [
                nn.Linear(input_size, hidden_size),
                nn.ReLU(),
                nn.Linear(hidden_size, hidden_size),
                nn.ReLU(),
                nn.Linear(hidden_size, action_count),
            ]

        def __call__(self, value: Any) -> Any:
            for layer in self.layers:
                value = layer(value)
            return value

else:

    class QNetwork:  # type: ignore[no-redef]
        def __init__(self, *_: object, **__: object) -> None:
            raise RuntimeError("MLX is not available on this host")


class ReplayBuffer:
    def __init__(self, capacity: int, seed: int) -> None:
        self._items: deque[
            tuple[NDArray[np.float32], int, float, NDArray[np.float32], bool, bool]
        ] = deque(maxlen=capacity)
        self._rng = random.Random(seed)

    def __len__(self) -> int:
        return len(self._items)

    def append(
        self,
        state: NDArray[np.float32],
        action: int,
        reward: float,
        next_state: NDArray[np.float32],
        done: bool,
        demonstration: bool,
    ) -> None:
        self._items.append((state, action, reward, next_state, done, demonstration))

    def sample(
        self,
        count: int,
    ) -> tuple[
        NDArray[np.float32],
        NDArray[np.int32],
        NDArray[np.float32],
        NDArray[np.float32],
        NDArray[np.float32],
        NDArray[np.float32],
    ]:
        batch = self._rng.sample(list(self._items), count)
        states, actions, rewards, next_states, dones, demonstrations = zip(
            *batch,
            strict=True,
        )
        return (
            np.stack(states),
            np.asarray(actions, dtype=np.int32),
            np.asarray(rewards, dtype=np.float32),
            np.stack(next_states),
            np.asarray(dones, dtype=np.float32),
            np.asarray(demonstrations, dtype=np.float32),
        )


class DQNPolicy:
    """MLX DQN policy and its context-sensitive SAR rescue action adapter."""

    action_names: ClassVar[tuple[str, ...]] = ACTION_NAMES

    def __init__(
        self,
        hidden_size: int = 128,
        seed: int = 0,
        *,
        observation_contract: str = OBSERVATION_CONTRACT,
        grid_size: int | None = None,
    ) -> None:
        if not MLX_AVAILABLE:
            raise RuntimeError("MLX is not available; training requires Apple Silicon")
        self.observation_contract = observation_contract
        self.grid_size = grid_size
        self.board_size_independent = observation_contract == OBSERVATION_CONTRACT
        if self.board_size_independent:
            self.input_size = observation_size()
        else:
            if grid_size is None:
                raise ValueError("legacy checkpoints require grid_size metadata")
            self.input_size = legacy_observation_size(grid_size)
        self.hidden_size = hidden_size
        mx.random.seed(seed)
        self.model = QNetwork(self.input_size, hidden_size, ACTION_COUNT)
        mx.eval(self.model.parameters())

    def action_values(self, observation: NDArray[np.float32]) -> NDArray[np.float32]:
        values = self.model(mx.array(observation[None, :]))
        return np.asarray(values[0], dtype=np.float32)

    def select_action(self, observation: NDArray[np.float32]) -> int:
        return int(np.argmax(self.action_values(observation)))

    def select_engine_action(self, engine: SimulationEngine) -> int:
        """Select a safety-constrained Q action with planner guidance."""
        observation = (
            encode_engine(engine)
            if self.board_size_independent
            else encode_legacy_engine(engine)
        )
        values = self.action_values(observation)
        agent = controlled_ugv(engine)
        if agent is None:
            return 4
        if interaction_action(engine, agent, "mask-probe") is None:
            values[3] = -np.inf
        if engine.rescued_count < len(engine.casualties):
            values[4] = -np.inf
        q_action = int(np.argmax(values))
        guidance = heuristic_action(engine)
        # A learned override must be decisive. This prevents compounding motion
        # errors while still allowing Q-learning to depart from the shortest
        # route when casualty utility provides a strong reason.
        if q_action != guidance and values[q_action] - values[guidance] < 5.0:
            return guidance
        return q_action

    def save(self, metadata: CheckpointMetadata) -> dict[str, object]:
        AGENTS_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = _safe_checkpoint_name(metadata.name)
        weights_path = AGENTS_DIR / f"{safe_name}.safetensors"
        metadata_path = AGENTS_DIR / f"{safe_name}.json"
        temp_weights = AGENTS_DIR / f".{safe_name}.tmp.safetensors"
        temp_metadata = AGENTS_DIR / f"{safe_name}.json.tmp"
        try:
            self.model.save_weights(str(temp_weights))
            temp_metadata.write_text(
                json.dumps(asdict(metadata), indent=2) + "\n",
                encoding="utf-8",
            )
            temp_weights.replace(weights_path)
            temp_metadata.replace(metadata_path)
        except Exception:
            temp_weights.unlink(missing_ok=True)
            temp_metadata.unlink(missing_ok=True)
            raise
        return checkpoint_summary(metadata_path)

    @classmethod
    def load(cls, name: str) -> DQNPolicy:
        metadata_path = checkpoint_path(name)
        raw = json.loads(metadata_path.read_text(encoding="utf-8"))
        observation_contract = str(raw.get("observation_contract", "global-grid-v1"))
        policy = cls(
            hidden_size=int(raw["hidden_size"]),
            observation_contract=observation_contract,
            grid_size=int(raw["grid_size"]) if "grid_size" in raw else None,
        )
        policy.model.load_weights(str(metadata_path.with_suffix(".safetensors")))
        mx.eval(policy.model.parameters())
        return policy

    def engine_action(self, engine: SimulationEngine, action: int) -> EngineAction | None:
        agent = controlled_ugv(engine)
        if agent is None:
            return None
        action_id = f"dqn-{engine.current_tick}-{ACTION_NAMES[action].lower()}"
        if action == 0:
            return EngineAction(action_id, agent.id, EngineActionType.MOVE_FORWARD)
        if action == 1:
            return EngineAction(action_id, agent.id, EngineActionType.TURN_LEFT)
        if action == 2:
            return EngineAction(action_id, agent.id, EngineActionType.TURN_RIGHT)
        if action == 3:
            return interaction_action(engine, agent, action_id)
        return None

    def step_engine(self, engine: SimulationEngine) -> dict[str, object]:
        if not self.board_size_independent and engine.grid.N != self.grid_size:
            raise ValueError(
                f"legacy agent requires a {self.grid_size}x{self.grid_size} scenario; "
                f"active scenario is {engine.grid.N}x{engine.grid.N}"
            )
        action_index = self.select_engine_action(engine)
        action = self.engine_action(engine, action_index)
        if action is not None:
            engine.queue_action(action)
        engine.tick()
        return {
            "action": ACTION_NAMES[action_index],
            "tick": engine.current_tick,
            "rescued_count": engine.rescued_count,
        }


def interaction_action(
    engine: SimulationEngine,
    agent: Agent,
    action_id: str,
) -> EngineAction | None:
    """Resolve the DQN's compact INTERACT intent against current world state."""
    if agent.payload is not None and _is_at_hospital(engine, agent.coord):
        return EngineAction(action_id, agent.id, EngineActionType.TRANSFER_CASUALTY)

    adjacent = [] if agent.payload is not None else [
        casualty
        for casualty in engine.casualties.values()
        if casualty.id not in engine.rescued_casualty_ids
        and casualty.transport_status != TransportStatus.LOADED
        and are_adjacent(agent.coord, casualty.coord)
    ]
    if adjacent:
        casualty = min(adjacent, key=_casualty_priority)
        if casualty.is_covered:
            return EngineAction(
                action_id,
                agent.id,
                EngineActionType.CLEAR_DEBRIS,
                target_coord=casualty.coord,
            )
        action_type = (
            EngineActionType.LOAD_CASUALTY
            if casualty.living_state is LivingState.ALIVE
            else EngineActionType.RETRIEVE_BODY
        )
        return EngineAction(
            action_id,
            agent.id,
            action_type,
            target_casualty_id=casualty.id,
        )

    ahead = coordinate_ahead(agent)
    if not engine.grid.is_in_bounds(ahead):
        return None
    if engine.grid.get_cell_status(ahead) is CellStatus.PASSABLE:
        return EngineAction(
            action_id,
            agent.id,
            EngineActionType.CLEAR_DEBRIS,
            target_coord=ahead,
        )
    if _building_at(engine, ahead):
        return EngineAction(
            action_id,
            agent.id,
            EngineActionType.BREACH_ENTRYWAY,
            target_coord=ahead,
        )
    return None


def heuristic_action(engine: SimulationEngine) -> int:
    """Shortest-path rescue demonstrator used to seed useful replay data."""
    agent = controlled_ugv(engine)
    if agent is None:
        return 4
    if interaction_action(engine, agent, "probe") is not None:
        return 3

    if agent.payload is not None:
        goals = _hospital_approach_cells(engine)
    else:
        casualties = [
            casualty
            for casualty in engine.casualties.values()
            if casualty.id not in engine.rescued_casualty_ids
            and casualty.transport_status != TransportStatus.LOADED
        ]
        if not casualties:
            return 4
        target = min(casualties, key=_casualty_priority)
        goals = _adjacent_ground_cells(engine, target.coord)
    next_coord = _next_path_step(engine, agent.coord, goals)
    if next_coord is None:
        return 4
    desired = _orientation_to(agent.coord, next_coord)
    if desired is agent.orientation:
        return 0
    orientations = list(Orientation)
    delta = (orientations.index(desired) - orientations.index(agent.orientation)) % 4
    return 2 if delta in (1, 2) else 1


def checkpoint_paths() -> dict[str, Path]:
    return {p.stem: p for directory in (BUNDLED_CHECKPOINTS, AGENTS_DIR) for p in directory.glob("*.json")}


def checkpoint_path(name: str) -> Path:
    key = _safe_checkpoint_name(name)
    return checkpoint_paths().get(key, AGENTS_DIR / f"{key}.json")


def list_checkpoints() -> list[dict[str, object]]:
    checkpoints: list[dict[str, object]] = []
    for _, path in sorted(checkpoint_paths().items()):
        try:
            checkpoints.append(checkpoint_summary(path))
        except (KeyError, OSError, TypeError, ValueError, json.JSONDecodeError):
            continue
    return checkpoints


def checkpoint_summary(path: Path) -> dict[str, object]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or raw.get("name") != path.stem:
        raise ValueError("Checkpoint metadata must identify the checkpoint by filename")
    team = raw.get("observation_contract") == TEAM_CONTRACT
    weights_path = path if team else path.with_suffix(".safetensors")
    return {
        "name": str(raw["name"]),
        "algorithm": str(raw["algorithm"]),
        "backend": str(raw["backend"]),
        "grid_size": int(raw["grid_size"]) if "grid_size" in raw else None,
        "board_size_independent": bool(raw.get("board_size_independent", False)),
        "observation_contract": str(raw.get("observation_contract", "global-grid-v1")),
        "sensor_range": int(raw.get("sensor_range", 0)),
        "training_grid_sizes": [
            int(size)
            for size in raw.get("training_grid_sizes", [raw.get("grid_size", 0)])
        ],
        "episodes_trained": int(raw["episodes_trained"]),
        "mean_rescued_last_20": float(raw["mean_rescued_last_20"]),
        "mean_reward_last_20": float(raw["mean_reward_last_20"]),
        "held_out_episodes": int(raw.get("held_out_episodes", 0)),
        "held_out_living_rescue_rate": float(raw.get("held_out_living_rescue_rate", 0.0)),
        "held_out_success_rate": float(raw.get("held_out_success_rate", 0.0)),
        "description": str(raw.get("description", "")),
        "controls": "team" if team else "single_ugv",
        "ready": weights_path.is_file(),
        "weights_bytes": weights_path.stat().st_size if weights_path.is_file() else 0,
    }


def _safe_checkpoint_name(name: str) -> str:
    safe = "".join(character for character in name if character.isalnum() or character in "-_")
    if not safe or safe != name:
        raise ValueError("checkpoint name may contain only letters, numbers, '-' and '_'")
    return safe


def _casualty_priority(casualty: Any) -> tuple[int, float, float, str]:
    survival_time = casualty.health / max(float(casualty.decay_rate), 0.001)
    deceased_rank = int(casualty.living_state is LivingState.DECEASED)
    return (deceased_rank, survival_time, casualty.health, casualty.id)


def _is_at_hospital(engine: SimulationEngine, coord: Coordinate) -> bool:
    for zone in engine.zones:
        if zone.get("zone_type") != "FIELD_HOSPITAL":
            continue
        for cell in zone.get("cells", []):
            hospital = Coordinate(int(cell["x"]), int(cell["y"]), int(cell["z"]))
            if coord == hospital or are_adjacent(coord, hospital):
                return True
    return False


def _hospital_approach_cells(engine: SimulationEngine) -> set[Coordinate]:
    cells: set[Coordinate] = set()
    for zone in engine.zones:
        if zone.get("zone_type") != "FIELD_HOSPITAL":
            continue
        for raw in zone.get("cells", []):
            coord = Coordinate(int(raw["x"]), int(raw["y"]), int(raw["z"]))
            cells.add(coord)
            cells.update(_adjacent_ground_cells(engine, coord))
    return cells


def _adjacent_ground_cells(engine: SimulationEngine, coord: Coordinate) -> set[Coordinate]:
    candidates = {
        Coordinate(coord.x - 1, coord.y, 0),
        Coordinate(coord.x + 1, coord.y, 0),
        Coordinate(coord.x, coord.y - 1, 0),
        Coordinate(coord.x, coord.y + 1, 0),
    }
    return {
        candidate
        for candidate in candidates
        if engine.grid.is_in_bounds(candidate)
        and engine.grid.get_cell_status(candidate) is not CellStatus.IMPASSABLE
    }


def _next_path_step(
    engine: SimulationEngine,
    start: Coordinate,
    goals: set[Coordinate],
) -> Coordinate | None:
    if start in goals:
        return None
    frontier = deque([start])
    previous: dict[Coordinate, Coordinate | None] = {start: None}
    occupied = {
        candidate.coord
        for candidate in engine.agents.values()
        if candidate.coord != start
    }
    goal: Coordinate | None = None
    while frontier:
        current = frontier.popleft()
        for neighbor in _adjacent_ground_cells(engine, current):
            if neighbor in previous or neighbor in occupied:
                continue
            previous[neighbor] = current
            if neighbor in goals:
                goal = neighbor
                frontier.clear()
                break
            frontier.append(neighbor)
    if goal is None:
        return None
    while previous[goal] != start:
        parent = previous[goal]
        if parent is None:
            return None
        goal = parent
    return goal


def _orientation_to(start: Coordinate, target: Coordinate) -> Orientation:
    if target.x > start.x:
        return Orientation.EAST
    if target.x < start.x:
        return Orientation.WEST
    if target.y > start.y:
        return Orientation.SOUTH
    return Orientation.NORTH


def _building_at(engine: SimulationEngine, coord: Coordinate) -> bool:
    key = (coord.x, coord.y, coord.z)
    return (
        engine.grid.get_cell_status(coord) is CellStatus.IMPASSABLE
        and any(key in building.cells for building in engine.buildings.values())
    )


def require_training_modules() -> tuple[Any, Any, Any]:
    if not MLX_AVAILABLE:
        raise RuntimeError("MLX training backend is unavailable on this host")
    return mx, nn, optim
