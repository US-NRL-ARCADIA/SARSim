"""Train and evaluate the shared rescue skill policy with independent Q updates."""

from __future__ import annotations

import json
import math
import random
from collections.abc import Callable
from pathlib import Path
from statistics import fmean
from threading import Event

from src.core.actions import EngineActionType
from src.core.casualties import TriageState
from src.core.engine import SimulationEngine
from src.utils.serializer import build_engine_from_scenario_definition
from src.utils.team_exercises import pier_search

from .team import SKILLS, TEAM_CONTRACT, TeamPolicy


def evaluate_team(
    policy: TeamPolicy, seed: int, count: int, sizes: tuple[int, ...]
) -> tuple[float, float]:
    successes = rescued = 0
    for i in range(count):
        engine = _exercise(seed + i, sizes, i)
        while not engine.ended:
            policy.step_engine(engine)
        successes += int(bool(engine.success))
        rescued += engine.objective_count
    return successes / count, rescued / (2 * count)


def _exercise(seed: int, sizes: tuple[int, ...], index: int) -> SimulationEngine:
    engine = build_engine_from_scenario_definition(
        pier_search(seed, relay=bool(index % 2), size=random.Random(seed).choice(sizes))
    )
    engine.perception_enabled = False
    return engine


def load_team(path: Path) -> TeamPolicy:
    record = json.loads(path.read_text(encoding="utf-8"))
    rows = record["q_values"]
    if (
        record.get("observation_contract") != TEAM_CONTRACT
        or record["action_names"] != list(SKILLS)
        or not isinstance(rows, dict)
        or not rows
        or not all(
            isinstance(row, list)
            and len(row) == len(SKILLS)
            and all(isinstance(n, (int, float)) and math.isfinite(n) for n in row)
            for row in rows.values()
        )
    ):
        raise ValueError("Invalid team rescue checkpoint")
    return TeamPolicy(rows)


def train_team(
    path: Path,
    episodes: int,
    seed: int,
    sizes: tuple[int, ...],
    max_steps: int,
    report: Callable[[dict[str, object]], None],
    stop: Event,
) -> dict[str, object]:
    policy, rng = TeamPolicy(), random.Random(seed)
    rewards: list[float] = []
    rescues: list[int] = []
    for i in range(episodes):
        if stop.is_set():
            break
        engine = _exercise(seed + i, sizes, i)
        decisions = policy.choices(engine)
        total = 0.0
        errors = []
        epsilon = max(0.04, 0.4 * (1 - i / episodes))
        for step in range(1, max_steps + 1):
            if stop.is_set():
                break
            skills = [policy.choose(d, rng, epsilon) for d in decisions]
            before = engine.objective_count
            picked_up = {u.id for u in engine.agents.values() if u.payload}
            untreated = {
                p.id for p in engine.casualties.values() if p.triage_state is TriageState.UNKNOWN
            }
            old_seen = set(policy.reports.seen)
            policy.advance(engine, decisions, skills)
            following = policy.choices(engine)
            shared = 8.0 * (engine.objective_count - before)
            if engine.ended:
                shared += 8.0 if engine.success else -12.0
            for d, skill, nxt in zip(decisions, skills, following, strict=True):
                opt, actor = d.options[skill], engine.agents[d.actor]
                reward = shared - 0.15
                if skill == "wait":
                    reward -= 0.4 if len(d.options) > 1 else 0
                if (
                    opt.kind == EngineActionType.TRIAGE
                    and opt.patient in untreated
                    and (engine.casualties[opt.patient].triage_state is not TriageState.UNKNOWN)
                ):
                    reward += 5
                if actor.payload and actor.id not in picked_up:
                    reward += 5
                if skill == "search" and opt.kind == EngineActionType.MOVE_FORWARD:
                    reward += 0.25 if policy.reports.seen.keys() - old_seen else 0
                row = policy.values.setdefault(d.state, [0.0] * len(SKILLS))
                future = policy.values.setdefault(nxt.state, [0.0] * len(SKILLS))
                best = max(future[SKILLS.index(a)] for a in nxt.options)
                idx = SKILLS.index(skill)
                delta = (
                    reward + (0 if engine.ended or step == max_steps else 0.90 * best) - row[idx]
                )
                row[idx] += 0.08 * delta
                errors.append(delta * delta)
                total += reward / len(decisions)
            decisions = following
            if engine.ended:
                break
        if stop.is_set():
            break
        rewards.append(total)
        rescues.append(engine.objective_count)
        report(
            {
                "episode": i + 1,
                "steps": step,
                "reward": total,
                "rescued": engine.objective_count,
                "casualties": len(engine.casualties),
                "loss": fmean(errors),
            }
        )
    if not rewards:
        return {}
    count = 0 if stop.is_set() else 32
    success, living = evaluate_team(policy, seed + 1_000_000, count, sizes) if count else (0.0, 0.0)
    result = {
        "name": path.stem,
        "algorithm": "Shared team Q-learning",
        "backend": "cpu",
        "observation_contract": TEAM_CONTRACT,
        "board_size_independent": True,
        "action_names": list(SKILLS),
        "episodes_trained": len(rewards),
        "seed": seed,
        "max_steps": max_steps,
        "training_grid_sizes": sizes,
        "held_out_episodes": count,
        "held_out_success_rate": success,
        "held_out_living_rescue_rate": living,
        "mean_rescued_last_20": fmean(rescues[-20:]),
        "mean_reward_last_20": fmean(rewards[-20:]),
        "description": "Coordinates every carrier and flying medic using shared sightings and public search sectors.",
        "q_values": policy.values,
    }
    # Replace only after writing a complete checkpoint; readers can activate the old one mid-save.
    temp = path.with_suffix(".team.tmp")
    temp.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    temp.replace(path)
    return {k: v for k, v in result.items() if k != "q_values"}
