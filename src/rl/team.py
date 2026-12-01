"""Cooperative grid-rescue policy. Only the observation adapter reads world state."""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, field
from typing import Literal

from src.core.actions import EngineAction
from src.core.actions import EngineActionType as Action
from src.core.agents import Agent, AgentClass, Orientation
from src.core.casualties import LivingState, TriageState
from src.core.engine import SimulationEngine
from src.core.grid import Coordinate
from src.core.perception import SensorRegime, perception_filter_for
from src.core.types import CellStatus, TransportStatus

TEAM_CONTRACT = "shared-rescue-options-v1"
Skill = Literal["evacuate", "stabilize", "search", "wait"]
SKILLS: tuple[Skill, ...] = ("evacuate", "stabilize", "search", "wait")
DELTAS = ((0, -1), (1, 0), (0, 1), (-1, 0))


def dist(a: Coordinate, b: Coordinate) -> int:
    return abs(a.x - b.x) + abs(a.y - b.y) + abs(a.z - b.z)


def coord_order(c: Coordinate) -> tuple[int, int, int]:
    return c.z, c.y, c.x


@dataclass(frozen=True)
class Patient:
    id: str
    coord: Coordinate
    untreated: bool
    covered: bool
    time_left: float


@dataclass
class Reports:
    seen: dict[Coordinate, CellStatus] = field(default_factory=dict)
    patients: dict[str, Patient] = field(default_factory=dict)

    def receive(self, engine: SimulationEngine) -> None:
        sensor = perception_filter_for(engine.sensor_config)
        visible: set[Coordinate] = set()
        for unit in engine.agents.values():
            visible.update(sensor.visible_cells(engine, unit))
            if engine.sensor_config.regime is SensorRegime.FULL:
                break
        for c in visible:
            self.seen[c] = engine.grid.get_cell_status(c)
        # Replace sightings only where a responder can currently see. Payloads
        # and completed hospital handoffs are also reported by the rescue team.
        payloads = {u.payload.id for u in engine.agents.values() if u.payload}
        self.patients = {
            k: p
            for k, p in self.patients.items()
            if p.coord not in visible and k not in payloads | engine.rescued_casualty_ids
        }
        for p in engine.casualties.values():
            if (
                p.coord in visible
                and p.living_state is LivingState.ALIVE
                and p.transport_status != TransportStatus.LOADED
                and p.id not in engine.rescued_casualty_ids
            ):
                self.patients[p.id] = Patient(
                    p.id,
                    p.coord,
                    p.triage_state is TriageState.UNKNOWN,
                    p.is_covered,
                    p.health / max(0.01, p.decay_rate),
                )


@dataclass(frozen=True)
class Option:
    kind: Action | None = None
    patient: str | None = None
    target: Coordinate | None = None


@dataclass
class Decision:
    actor: str
    state: str
    options: dict[Skill, Option]


def _route(
    unit: Agent,
    goals: set[Coordinate],
    size: int,
    reports: Reports,
    occupied: set[Coordinate],
) -> Option | None:
    """One move towards the nearest goal using reported terrain and team positions."""
    origin = unit.coord
    if origin in goals:
        return None
    queue: deque[tuple[Coordinate, int | None]] = deque([(origin, None)])
    seen = {origin}
    facing = list(Orientation).index(unit.orientation)
    while queue:
        at, first = queue.popleft()
        for turn in (0, 1, -1, 2):
            i = (facing + turn) % 4
            dx, dy = DELTAS[i]
            c = Coordinate(at.x + dx, at.y + dy, at.z)
            if c in seen or c in occupied or not (0 <= c.x < size and 0 <= c.y < size):
                continue
            status = reports.seen.get(c)
            if status == CellStatus.IMPASSABLE or (
                status == CellStatus.PASSABLE and unit.agent_class is AgentClass.UGV
            ):
                continue
            seen.add(c)
            heading = i if first is None else first
            if c in goals:
                if heading == facing:
                    return Option(Action.MOVE_FORWARD)
                return Option(
                    Action.TURN_LEFT if (heading - facing) % 4 == 3 else Action.TURN_RIGHT
                )
            queue.append((c, heading))
    return None


def _neighbors(c: Coordinate) -> set[Coordinate]:
    return {Coordinate(c.x + dx, c.y + dy, c.z) for dx, dy in DELTAS}


def _assign(units: list[Agent], patients: list[Patient]) -> dict[str, Patient]:
    pairs = sorted(
        ((dist(u.coord, p.coord), p.time_left, u.id, p.id, p) for u in units for p in patients),
        key=lambda pair: pair[:4],
    )
    assigned: dict[str, Patient] = {}
    taken: set[str] = set()
    for _, _, uid, pid, patient in pairs:
        if uid not in assigned and pid not in taken:
            assigned[uid] = patient
            taken.add(pid)
    return assigned


class TeamPolicy:
    """Shared Q table chooses a skill per responder from the same pre-tick reports."""

    board_size_independent = True
    grid_size = None
    observation_contract = TEAM_CONTRACT

    def __init__(self, values: dict[str, list[float]] | None = None) -> None:
        self.values = values if values is not None else {}
        self.reports = Reports()
        self._engine: SimulationEngine | None = None

    def choices(self, engine: SimulationEngine) -> list[Decision]:
        if self._engine is not engine:
            self._engine, self.reports = engine, Reports()
        self.reports.receive(engine)
        units = sorted(engine.agents.values(), key=lambda u: u.id)
        carriers = [u for u in units if u.agent_class is AgentClass.UGV and not u.payload]
        medics = [u for u in units if u.agent_class is AgentClass.UAV]
        patients = list(self.reports.patients.values())
        assignments = _assign(carriers, patients) | _assign(
            medics, [p for p in patients if p.untreated and not p.covered]
        )

        # Search sectors and aid stations are public briefing data, not incident positions.
        def zones(kind: str) -> set[Coordinate]:
            return {
                Coordinate(c["x"], c["y"], c["z"])
                for z in engine.zones
                if z.get("zone_type") == kind
                for c in z["cells"]
            }

        aid = zones("FIELD_HOSPITAL")
        size = engine.grid.N
        sectors = zones("SEARCH_AREA") or {
            Coordinate(x, y, 0) for x in range(size) for y in range(size)
        }
        remaining = sectors - self.reports.seen.keys()
        reserved: dict[AgentClass, set[Coordinate]] = {cls: set() for cls in AgentClass}
        decisions = []
        for u in units:
            air = u.agent_class is AgentClass.UAV
            occupied = {other.coord for other in units if other is not u}
            options: dict[Skill, Option] = {}
            p = assignments.get(u.id)

            def route(
                goals: set[Coordinate], unit: Agent = u, obstacles: set[Coordinate] = occupied
            ) -> Option | None:
                return _route(unit, goals, size, self.reports, obstacles)

            if u.payload:
                approach = aid | {c for h in aid for c in _neighbors(h)}
                evacuation = (
                    Option(Action.TRANSFER_CASUALTY) if u.coord in approach else route(approach)
                )
                if evacuation:
                    options["evacuate"] = evacuation
            elif p:
                if air and engine.sensor_config.uav_downward_range:
                    above = Coordinate(p.coord.x, p.coord.y, p.coord.z + 1)
                    if u.coord == above:
                        options["stabilize"] = Option(Action.TRIAGE, p.id)
                    elif u.coord.z > above.z:
                        options["stabilize"] = Option(Action.DESCEND)
                    elif move := route({above}):
                        options["stabilize"] = move
                elif not air:
                    if u.coord in _neighbors(p.coord):
                        options["evacuate"] = (
                            Option(Action.CLEAR_DEBRIS, target=p.coord)
                            if p.covered
                            else Option(Action.LOAD_CASUALTY, p.id)
                        )
                        if p.untreated and not p.covered:
                            options["stabilize"] = Option(Action.TRIAGE, p.id)
                    elif move := route(_neighbors(p.coord)):
                        options["evacuate"] = move
            if not u.payload and remaining and (not air or engine.sensor_config.uav_downward_range):
                # Reserve separate survey cells within each same-altitude team.
                for c in sorted(
                    remaining - reserved[u.agent_class],
                    key=lambda c: (dist(u.coord, c), coord_order(c)),
                ):
                    if air and u.coord.z > engine.sensor_config.uav_downward_range:
                        options["search"] = Option(Action.DESCEND)
                    elif move := route({Coordinate(c.x, c.y, u.coord.z)}):
                        options["search"] = move
                    if "search" in options:
                        reserved[u.agent_class].add(c)
                        break
            options["wait"] = Option()
            key = ":".join(
                (
                    "air" if air else "ground",
                    "loaded" if u.payload else "free",
                    "urgent" if p and p.time_left < 9 else "routine",
                    ",".join(options),
                )
            )
            decisions.append(Decision(u.id, key, options))
        return decisions

    def choose(self, d: Decision, rng: random.Random | None = None, epsilon: float = 0) -> Skill:
        if rng and rng.random() < epsilon:
            return rng.choice(list(d.options))
        row = self.values.get(d.state, [0.0] * len(SKILLS))
        return max(d.options, key=lambda skill: row[SKILLS.index(skill)])

    @staticmethod
    def advance(engine: SimulationEngine, decisions: list[Decision], skills: list[Skill]) -> None:
        for d, skill in zip(decisions, skills, strict=True):
            opt = d.options[skill]
            if opt.kind is not None:
                engine.queue_action(
                    EngineAction(
                        f"team-{engine.current_tick}-{d.actor}",
                        d.actor,
                        opt.kind,
                        target_casualty_id=opt.patient,
                        target_coord=opt.target,
                    )
                )
        engine.tick()

    def step_engine(self, engine: SimulationEngine) -> dict[str, object]:
        decisions = self.choices(engine)
        skills = [self.choose(d) for d in decisions]
        self.advance(engine, decisions, skills)
        actions = {}
        for d, skill in zip(decisions, skills, strict=True):
            kind = d.options[skill].kind
            actions[d.actor] = {"skill": skill, "action": kind.name if kind else "WAIT"}
        return {
            "tick": engine.current_tick,
            "rescued_count": engine.rescued_count,
            "actions": actions,
        }
