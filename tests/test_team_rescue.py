from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from src.api.server import app
from src.api.state import reset_engine
from src.core.actions import EngineAction, EngineActionType
from src.gym_env import SARSimAction, SARSimFOVEnv, SARSimMiniGridEnv, SARSimTeamEnv
from src.rl.dqn import checkpoint_path
from src.rl.team_training import load_team
from src.utils.serializer import build_engine_from_scenario_definition
from src.utils.team_exercises import pier_search, quay_dispatch


@pytest.mark.parametrize("env_type", [SARSimFOVEnv, SARSimMiniGridEnv])
def test_downward_observation_is_bounded_occluded_and_configurable(
    env_type: type[SARSimFOVEnv],
) -> None:
    scenario = pier_search(5)
    scenario["grid"]["Z"] = 3
    scenario["agents"][1]["coord"] = {"x": 7, "y": 1, "z": 2}
    scenario["perception"]["uav_downward_range"] = 2
    env = env_type(scenario)
    obs, info = env.reset()
    i = info["agent_ids"].index("Medic 1")
    assert obs["visibility"][i, :, 1, 7].tolist() == [1, 1, 1]
    assert obs["casualties"][i, 0, 0] == 1
    # Same column only; aerial sight does not unmask an adjacent ground tile.
    assert obs["visibility"][i, 0, 1, 6] == 0
    for obstacle in ("smoke", "wall", "roof"):
        altered = deepcopy(scenario)
        middle = {"x": 7, "y": 1, "z": 1}
        if obstacle == "smoke":
            altered["grid"]["smoke"] = [{"coord": middle, "density": 0.1}]
        elif obstacle == "wall":
            altered["grid"]["cells"].append({"coord": middle, "status": "IMPASSABLE"})
        else:
            altered["buildings"][0]["cells"].append(
                {"coord": middle, "integrity": 1, "collapsed": False}
            )
        obscured, _ = env_type(altered).reset()
        assert obscured["visibility"][i, :, 1, 7].tolist() == [0, 1, 1]
        assert obscured["casualties"][i, 0, 0] == 0
    flat, _ = env_type(scenario, uav_downward_range=0).reset()
    assert flat["visibility"][i, :, 1, 7].tolist() == [0, 0, 1]
    shallow, _ = env_type(scenario, uav_downward_range=1).reset()
    assert shallow["visibility"][i, :, 1, 7].tolist() == [0, 1, 1]


def test_joint_gym_tick_and_airborne_triage() -> None:
    scenario = pier_search(5)
    env = SARSimTeamEnv(scenario, max_agents=4)
    obs, info = env.reset()
    assert env.observation_space.contains(obs)
    act = env.action_space.sample()
    act["action_type"] = np.full(4, int(SARSimAction.MOVE_FORWARD))
    for _ in range(2):
        obs, _, _, _, _ = env.step(act)
    assert env.engine.current_tick == 2
    assert all(
        u.coord.x == (7 if u.id.startswith("Medic") else 2) for u in env.engine.agents.values()
    )
    act["action_type"] = np.array(
        [int(SARSimAction.TRIAGE) if u.startswith("Medic") else 0 for u in info["agent_ids"]]
    )
    act["target_casualty"] = np.array([0, 0, 0, 1])
    _, _, done, _, _ = env.step(act)
    assert not done
    assert all(p.decay_rate == 0.5 for p in env.engine.casualties.values())


@pytest.mark.parametrize(
    "depth,altitude,smoke,expected",
    [(0, 1, False, False), (2, 2, False, False), (1, 1, True, False), (1, 1, False, True)],
)
def test_triage_requires_contact_below_drone(
    depth: int, altitude: int, smoke: bool, expected: bool
) -> None:
    s = pier_search(5)
    s["grid"]["Z"] = 3
    s["perception"]["uav_downward_range"] = depth
    s["agents"][1]["coord"] = {**s["casualties"][0]["coord"], "z": altitude}
    e = build_engine_from_scenario_definition(s)
    if smoke:
        e.grid.set_smoke_density(e.agents["Medic 1"].coord, 0.5)
    e.queue_action(
        EngineAction("triage", "Medic 1", EngineActionType.TRIAGE, target_casualty_id="Crew 1")
    )
    e.tick()
    assert (e.casualties["Crew 1"].decay_rate == 0.5) == expected


@pytest.mark.parametrize("relay", [True, False])
@pytest.mark.parametrize(
    "restriction", ["none", "idle_air", "no_triage", "no_lookdown", "delay_first_scout"]
)
def test_bundled_checkpoint_needs_scouting_and_triage(relay: bool, restriction: str) -> None:
    s = pier_search(5, relay=relay)
    if restriction == "no_lookdown":
        s["perception"]["uav_downward_range"] = 0
    e = build_engine_from_scenario_definition(s)
    e.perception_enabled = False
    p = load_team(checkpoint_path("team_rescue"))
    while not e.ended:
        decisions = p.choices(e)
        skills = [p.choose(d) for d in decisions]
        for i, (d, skill) in enumerate(zip(decisions, skills, strict=True)):
            if (
                (
                    restriction == "idle_air"
                    or restriction == "delay_first_scout"
                    and e.current_tick == 0
                )
                and d.actor.startswith("Medic")
                or restriction == "no_triage"
                and d.options[skill].kind == EngineActionType.TRIAGE
            ):
                skills[i] = "wait"
        p.advance(e, decisions, skills)
    assert e.success == (restriction == "none")
    assert e.objective_count == (2 if restriction == "none" else 0)


def test_reports_do_not_read_hidden_patient_locations_or_keep_old_mission_memory() -> None:
    p = load_team(checkpoint_path("team_rescue"))
    cases = [build_engine_from_scenario_definition(quay_dispatch(seed)) for seed in (0, 1)]
    assert cases[0].casualties["Crew 1"].coord != cases[1].casualties["Crew 1"].coord
    first = [p.choices(e) for e in cases]
    assert first[0] == first[1] and not p.reports.patients
    reports = []
    for e in cases:
        p.step_engine(e)
        p.choices(e)
        reports.append(p.reports.patients["Crew 1"].coord)
    assert reports[0] != reports[1]
    p.choices(build_engine_from_scenario_definition(quay_dispatch(0)))
    assert not p.reports.patients


def test_forked_quay_scout_report_changes_the_rescue_outcome() -> None:
    for scout, expected in ((True, True), (False, False)):
        e = build_engine_from_scenario_definition(quay_dispatch(0))
        p = load_team(checkpoint_path("team_rescue"))
        while not e.ended:
            ds = p.choices(e)
            p.advance(e, ds, [p.choose(d) if scout or d.actor == "Carrier" else "wait" for d in ds])
        assert e.success == expected
        assert all(c.living_state.name == "ALIVE" for c in e.casualties.values())


def test_api_runs_team_and_exposes_downward_telemetry() -> None:
    client = TestClient(app)
    try:
        assert client.post(
            "/scenario/load-from-path", json={"filepath": "editor/twin_berth_search.json"}
        ).is_success
        assert client.post("/agents/team_rescue/activate").json()["status"] == "ok"
        first = client.post("/agents/step").json()
        assert first["tick"] == 1 and len(first["actions"]) == 4
        state = client.get("/state").json()
        assert state["perception"]["uav_downward_range"] == 1
        assert state["agents"]["Medic 1"]["observation"]["downward_samples"][0]["z"] == 0
        assert client.get("/scenario/current").json()["perception"]["uav_downward_range"] == 1
        for _ in range(28):
            if client.get("/state").json()["ended"]:
                break
            assert client.post("/agents/step").is_success
        assert client.get("/state").json()["success"]
        assert client.post("/scenario/reset").is_success
        assert client.post("/agents/step").json()["actions"] == first["actions"]
    finally:
        reset_engine()


def test_team_training_saves_a_reloadable_cpu_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from src.rl import dqn, training

    monkeypatch.setattr(dqn, "AGENTS_DIR", tmp_path)
    monkeypatch.setattr(training, "AGENTS_DIR", tmp_path)
    monkeypatch.setattr(training, "backend_status", lambda: {"available": False})
    manager = training.TrainingManager()
    manager.start(
        training.TrainingConfig(
            name="test_team",
            algorithm="team_q",
            episodes=4,
            min_grid_size=8,
            grid_size=8,
            max_steps=28,
        )
    )
    assert manager._thread is not None
    manager._thread.join(timeout=20)
    status = manager.status()
    assert status["state"] == "completed", status["message"]
    assert status["episode"] == 4
    assert manager.activate("test_team")["observation_contract"] == "shared-rescue-options-v1"
    assert any(a["name"] == "test_team" and a["controls"] == "team" for a in dqn.list_checkpoints())
    engine = build_engine_from_scenario_definition(pier_search(0))
    report = manager.step_active(engine)
    assert set(report["actions"]) == set(engine.agents)
    assert report["tick"] == 1
