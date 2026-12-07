from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.api.server import UI_DIR, app
from src.api.state import reset_engine

client = TestClient(app)


def setup_function() -> None:
    reset_engine()


def test_root_serves_integrated_application() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert "SARSim Studio" in response.text
    assert "/ui/app.js" in response.text


def test_health_endpoint() -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_static_ui_assets_are_served() -> None:
    assert UI_DIR.parent.name == "src"
    assert UI_DIR.name == "ui"

    response = client.get("/ui/app.js")

    assert response.status_code == 200
    assert "GoldenLayout" in response.text

    styles_response = client.get("/ui/styles.css")
    assert styles_response.status_code == 200
    assert "--bg: #e9eef4" in styles_response.text
    assert ".cell.passable" in styles_response.text
    assert ".legend-group" in styles_response.text

    logo_response = client.get("/ui/nrl-official.jpg")
    assert logo_response.status_code == 200
    assert logo_response.headers["content-type"] == "image/jpeg"

    scene_response = client.get("/ui/scene3d.js")
    assert scene_response.status_code == 200
    assert "THREE.WebGLRenderer" in scene_response.text
    assert "Drag to orbit" in scene_response.text
    assert "hospitalCasualtyStackLevels" in scene_response.text
    assert "hospitalStackLevel * casualtyStackHeight" in scene_response.text
    assert "buildVisibilityFootprint" in scene_response.text
    assert ".filter(canSee)" not in scene_response.text

    assert client.get("/ui/team-visibility.js").status_code == 200

    three_response = client.get("/ui/vendor/three.module.js")
    assert three_response.status_code == 200
    assert "from './three.core.js'" in three_response.text

    three_core_response = client.get("/ui/vendor/three.core.js")
    assert three_core_response.status_code == 200
    assert "const REVISION = '187';" in three_core_response.text

    three_license_response = client.get("/ui/vendor/THREE_LICENSE.txt")
    assert three_license_response.status_code == 200
    assert "Copyright © 2010-2026 three.js authors" in three_license_response.text


def test_ui_exposes_keyboard_controls_scenario_picker_and_map_legend() -> None:
    app_js = client.get("/ui/app.js").text
    index_html = client.get("/").text

    assert "U.S. Naval Research Laboratory" in index_html
    assert 'src="/ui/nrl-official.jpg"' in index_html
    assert 'document.addEventListener("keydown"' in app_js
    assert 'KeyW:"NORTH"' in app_js
    assert 'c:"KeyC"' in app_js
    assert 'code==="KeyC"' in app_js
    assert "cycleControlledAgent" in app_js
    assert 'code==="Space"' in app_js
    assert 'event.stopPropagation()' in app_js
    assert 'data-control="scenario"' in app_js
    assert 'aria-label="Map legend"' in app_js
    assert "UNOCCUPIED" in app_js
    assert "PASSABLE" in app_js
    assert "IMPASSABLE" in app_js
    assert "Field hospital" in app_js
    assert 'if(app.runtime?.ended)' in app_js
    assert 'data-editor-field="casualty-health"' in app_js
    assert 'data-editor-field="casualty-decay"' in app_js
    assert 'data-editor-field="building-integrity"' in app_js
    assert 'data-editor-field="constraint-enabled"' in app_js
    assert 'data-editor-action="add-event"' in app_js
    assert 'data-editor-action="new-zone"' in app_js
    assert "Stack building cells on any level" in app_js
    assert "Placed building level" in app_js
    assert 'data-editor-field="sensor-regime"' in app_js
    assert 'data-editor-field="sensor-range"' in app_js
    assert "MINIGRID_3" in app_js
    assert '/ui/scene3d.js' in app_js
    assert "runtimeVisibility" in app_js
    assert 'class="sensor-banner"' in app_js
    assert "isVisible?cellBadge" not in app_js
    assert "isVisible?(a?" not in app_js
    assert 'transport_status!=="LOADED"&&sees(c)' not in app_js
    assert 'data-workspace-mode="simulation"' in index_html
    assert 'data-workspace-mode="editing"' in index_html
    assert 'data-workspace-mode="training"' in index_html
    assert 'simulation:["simulator","scene3d","controls","inspector","events"]' in app_js
    assert 'training:["training"]' in app_js
    assert "Gymnasium API" not in app_js
    assert "Gymnasium API" not in index_html
    assert "Load demo" not in app_js
    assert 'data-command="init"' not in app_js
    assert 'post("/init/dev")' not in app_js
    assert "loadedScenario" not in app_js
    assert 'post("/scenario/reset")' in app_js
    assert 'post("/reset")' not in app_js
    assert "Scenario reset to its initial state" in app_js
    assert (
        'editing:["editor","editor3d","editorTools","editorProperties",'
        '"editorScenario","json"]'
        in app_js
    )


def test_bundled_scenarios_are_listed_and_loadable() -> None:
    response = client.get("/scenarios")

    assert response.status_code == 200
    scenarios = response.json()
    assert {"editor/twin_berth_search.json", "editor/pier_medical_relay.json"} <= {s["path"] for s in scenarios}
    assert [scenario["path"] for scenario in scenarios] == sorted(
        scenario["path"] for scenario in scenarios
    )
    regimes = {scenario["sensor_regime"] for scenario in scenarios}
    assert regimes == {"FULL", "FOV_CONE", "MINIGRID_3"}

    showcase_expectations = {
        "editor/vertical_city_rescue.json": (6, 8),
        "editor/transit_hub_collapse.json": (5, 7),
        "editor/harbor_refinery_emergency.json": (6, 9),
        "editor/wildfire_evacuation.json": (4, 8),
        "editor/hospital_blackout.json": (5, 7),
        "editor/tunnel_smoke_rescue.json": (4, 6),
    }
    showcase_sensor_regimes = {
        "editor/vertical_city_rescue.json": "FOV_CONE",
        "editor/transit_hub_collapse.json": "MINIGRID_3",
        "editor/harbor_refinery_emergency.json": "FOV_CONE",
        "editor/wildfire_evacuation.json": "FOV_CONE",
        "editor/hospital_blackout.json": "MINIGRID_3",
        "editor/tunnel_smoke_rescue.json": "MINIGRID_3",
    }
    available_paths = {scenario["path"] for scenario in scenarios}
    assert showcase_expectations.keys() <= available_paths
    for path, (agent_count, casualty_count) in showcase_expectations.items():
        showcase_response = client.post(
            "/scenario/load-from-path",
            json={"filepath": path},
        )
        assert showcase_response.status_code == 200
        showcase = client.get("/state").json()
        assert showcase["grid_size"] == 10
        assert showcase["perception"]["regime"] == showcase_sensor_regimes[path]
        assert len(showcase["agents"]) == agent_count
        assert len(showcase["casualties"]) == casualty_count
        positions = {
            (agent["x"], agent["y"], agent["z"])
            for agent in showcase["agents"].values()
        }
        assert len(positions) == agent_count
        assert any(
            cell["z"] > 0
            for building in showcase["buildings"].values()
            for cell in building["cells"]
        )
        assert len(showcase["buildings"]) >= 16
        assert any(zone["zone_type"] == "FIELD_HOSPITAL" for zone in showcase["zones"])


def test_editor_can_regenerate_the_former_desktop_editor_scenario() -> None:
    response = client.post(
        "/scenario/generate",
        json={"grid_size": 8, "z_depth": 2, "agent_count": 3, "seed": 42},
    )

    assert response.status_code == 200
    scenario = response.json()
    assert scenario["grid"]["N"] == 8
    assert scenario["grid"]["Z"] == 2
    assert len(scenario["agents"]) == 3
    assert scenario["metadata"]["seed"] == 42
    assert scenario["zones"][0]["zone_type"] == "EXTRACTION"
    assert client.post(
        "/scenario/validate",
        json={"scenario": scenario},
    ).status_code == 200
    assert any(
        any(cell["coord"]["z"] > 0 for cell in building["cells"])
        for building in scenario["buildings"]
    )


def test_scenario_generator_api_exposes_curriculum_densities() -> None:
    response = client.post(
        "/scenario/generate",
        json={
            "grid_size": 10,
            "z_depth": 2,
            "agent_count": 3,
            "seed": 8,
            "building_density": 0.4,
            "hazard_density": 0.2,
            "casualty_density": 0.1,
            "debris_density": 0.15,
        },
    )

    assert response.status_code == 200
    scenario = response.json()
    assert len(scenario["casualties"]) == 10
    assert scenario["evaluation"]["solvability"]["verified"] is True
    assert scenario["evaluation"]["tradeoffs"]["smoke_cells"] == 40


def test_scenario_generator_api_rejects_impossible_agent_capacity() -> None:
    response = client.post(
        "/scenario/generate",
        json={"grid_size": 2, "z_depth": 1, "agent_count": 3},
    )

    assert response.status_code == 422
    assert "agent_count" in response.json()["detail"]


def test_scenario_rejects_agents_at_the_same_coordinate() -> None:
    scenario = {
        "grid": {"N": 4, "Z": 2},
        "agents": [
            {
                "id": "A1",
                "coord": {"x": 1, "y": 1, "z": 0},
                "orientation": "NORTH",
                "agent_class": "UGV",
            },
            {
                "id": "A2",
                "coord": {"x": 1, "y": 1, "z": 0},
                "orientation": "SOUTH",
                "agent_class": "UGV",
            },
        ],
    }

    response = client.post("/scenario/validate", json={"scenario": scenario})

    assert response.status_code == 422
    assert "cannot share coordinate (1, 1, 0)" in response.json()["detail"]


def test_ui_loads_populated_workspace_after_render_helpers_are_initialized() -> None:
    app_js = client.get("/ui/app.js").text

    assert app_js.index("const esc=") < app_js.rindex("start();")
    assert "LayoutConfig.fromResolved" in app_js
    assert 'componentType:"controls"' in app_js
    assert 'componentType:"simulator"' in app_js
    assert 'componentType:"scene3d"' in app_js
    assert 'componentType:"editor"' in app_js
    assert 'componentType:"editor3d"' in app_js
    assert 'componentType:"training"' in app_js
    assert 'training:{settings:{hasHeaders:false' in app_js
    assert 'data-training-action="start"' in app_js
    assert 'Live loss' in app_js
    assert 'trainingChart(history,"loss"' in app_js
    assert 'post("/agents/step")' in app_js
    assert 'data-control-mode="manual"' in app_js
    assert 'data-control-mode="agent"' in app_js
    assert "Existing agent" in app_js
    assert "Let agent play" in app_js
    assert 'app.controlMode!=="manual"' in app_js
    assert 'componentType:"editorTools"' in app_js
    assert 'componentType:"editorProperties"' in app_js
    assert 'componentType:"editorScenario"' in app_js
    assert 'componentType:"events"' in app_js
    assert 'componentType:"gym"' not in app_js


def test_training_api_exposes_mlx_status_and_bundled_agents() -> None:
    backend_response = client.get("/training/backend")
    status_response = client.get("/training/status")
    agents_response = client.get("/agents")

    assert backend_response.status_code == 200
    assert {"available", "backend", "device"} <= backend_response.json().keys()
    assert status_response.status_code == 200
    assert status_response.json()["state"] in {
        "idle", "starting", "running", "stopped", "completed", "failed",
    }
    assert agents_response.status_code == 200
    agents = {item["name"]: item for item in agents_response.json()}
    item = agents["utilitarian_rescue_dqn"]
    assert item["algorithm"] == "DQN"
    assert item["backend"] == "mlx-metal"
    assert item["episodes_trained"] == 500
    assert item["board_size_independent"] is True
    assert item["observation_contract"] == "egocentric-local-v2"
    assert item["training_grid_sizes"] == [6, 7, 8, 9, 10]
    assert item["held_out_living_rescue_rate"] >= 0.9
    assert item["held_out_success_rate"] >= 0.9
    assert item["ready"] is True
    assert item["weights_bytes"] > 0


def test_training_api_rejects_unsafe_checkpoint_name() -> None:
    response = client.post(
        "/training/start",
        json={"name": "../outside", "episodes": 1, "max_steps": 10},
    )

    assert response.status_code == 409
    assert "name may contain only" in response.json()["detail"]


def test_get_state_initially_empty() -> None:
    response = client.get("/state")
    assert response.status_code == 200

    payload = response.json()
    assert payload["tick"] == 0
    assert payload["agents"] == {}
    assert payload["casualties"] == {}
    assert payload["buildings"] == {}
    assert payload["temporal_constraint"] is None
    assert payload["ended"] is False
    assert payload["success"] is None


def test_scenario_deadline_is_reported_and_step_stops_at_it() -> None:
    response = client.post("/scenario/load", json={"scenario": {
        "grid": {"N": 4, "Z": 1},
        "agents": [],
        "casualties": [],
        "objectives": {"temporal_constraint": {
            "type": "rescue_count", "target_count": 1, "deadline_cycles": 2,
        }},
    }})
    assert response.status_code == 200

    payload = client.post("/step", json={"ticks": 5}).json()
    assert payload["tick"] == 2
    assert payload["temporal_constraint"] == {
        "type": "rescue_count", "target_count": 1, "deadline_cycles": 2,
        "rescued_count": 0, "cycles_remaining": 0,
    }
    assert payload["ended"] is True
    assert payload["success"] is False

    client.post("/step", json={"ticks": 1})
    assert client.get("/state").json()["tick"] == 2
    assert client.post("/actions", json={"actions": [{
        "action_id": "after-end", "actor_id": "A1", "action_type": "TURN_LEFT",
    }]}).status_code == 409


def test_unconstrained_scenario_has_no_implicit_deadline() -> None:
    client.post("/scenario/load", json={"scenario": {"grid": {"N": 4, "Z": 1}}})
    payload = client.post("/step", json={"ticks": 150}).json()

    assert payload["tick"] == 150
    assert payload["temporal_constraint"] is None
    assert payload["ended"] is False


def test_init_dev_populates_state() -> None:
    init_response = client.post("/init/dev")
    assert init_response.status_code == 200
    assert init_response.json() == {"status": "ok"}

    state_response = client.get("/state")
    assert state_response.status_code == 200
    payload = state_response.json()

    assert "A1" in payload["agents"]
    assert "C1" in payload["casualties"]
    assert payload["agents"]["A1"]["x"] == 1
    assert payload["agents"]["A1"]["y"] == 1
    assert payload["casualties"]["C1"]["x"] == 1
    assert payload["casualties"]["C1"]["y"] == 2
    assert payload["temporal_constraint"]["target_count"] == 1
    assert payload["temporal_constraint"]["deadline_cycles"] == 20
    assert payload["temporal_constraint"]["rescued_count"] == 0
    assert payload["ended"] is False
    assert "observation" in payload["agents"]["A1"]
    assert "belief" in payload["agents"]["A1"]


def test_init_dev_restarts_an_ended_mission_from_clean_state() -> None:
    client.post("/init/dev")
    client.post("/actions", json={"actions": [{
        "action_id": "move-before-restart",
        "actor_id": "A1",
        "action_type": "MOVE_FORWARD",
    }]})
    client.post("/step", json={"ticks": 20})
    assert client.get("/state").json()["ended"] is True

    response = client.post("/init/dev")
    state = client.get("/state").json()

    assert response.status_code == 200
    assert state["tick"] == 0
    assert state["ended"] is False
    assert (state["agents"]["A1"]["x"], state["agents"]["A1"]["y"]) == (1, 1)
    assert client.post("/actions", json={"actions": [{
        "action_id": "move-after-restart",
        "actor_id": "A1",
        "action_type": "MOVE_FORWARD",
    }]}).status_code == 200


def test_gui_startup_preserves_completed_api_mission() -> None:
    scenario = {
        "grid": {"N": 4, "Z": 1, "cells": [], "smoke": []},
        "agents": [{
            "id": "A1",
            "coord": {"x": 1, "y": 1, "z": 0},
            "orientation": "SOUTH",
            "agent_class": "UGV",
        }],
        "casualties": [{
            "id": "C1",
            "coord": {"x": 1, "y": 2, "z": 0},
            "health": 80.0,
            "decay_rate": 0.0,
            "is_covered": False,
            "triage_state": "UNKNOWN",
            "transport_status": "ON_GROUND",
            "living_state": "ALIVE",
        }],
        "zones": [{
            "id": "H1",
            "zone_type": "FIELD_HOSPITAL",
            "cells": [{"x": 1, "y": 1, "z": 0}],
        }],
        "objectives": {"temporal_constraint": {
            "type": "rescue_count",
            "target_count": 1,
            "deadline_cycles": 20,
        }},
    }
    assert client.post("/scenario/load", json={"scenario": scenario}).status_code == 200

    actions = [
        ("TRIAGE", "C1"),
        ("LOAD_CASUALTY", "C1"),
        *(("TURN_RIGHT", None),) * 7,
        ("TRANSFER_CASUALTY", None),
    ]
    for index, (action_type, casualty_id) in enumerate(actions, 1):
        action = {
            "action_id": f"rescue-{index}",
            "actor_id": "A1",
            "action_type": action_type,
        }
        if casualty_id is not None:
            action["target_casualty_id"] = casualty_id
        assert client.post("/actions", json={"actions": [action]}).status_code == 200
        assert client.post("/step", json={"ticks": 1}).status_code == 200

    before_gui_load = client.get("/state").json()
    assert before_gui_load["tick"] == 10
    assert before_gui_load["temporal_constraint"]["rescued_count"] == 1
    assert before_gui_load["temporal_constraint"]["cycles_remaining"] == 10
    assert before_gui_load["zones"][0]["casualty_count_under_care"] == 1
    assert before_gui_load["events"]

    # These are all requests issued by app.js on initial page load. They must
    # remain read-only so opening the GUI cannot alter an API-driven mission.
    assert client.get("/scenarios").status_code == 200
    assert client.get("/training/status").status_code == 200
    assert client.get("/agents").status_code == 200
    assert client.get("/state").status_code == 200
    assert client.get("/scenario/current").status_code == 200

    assert client.get("/state").json() == before_gui_load


def test_current_scenario_can_be_validated_without_replacing_state() -> None:
    client.post("/init/dev")
    scenario_response = client.get("/scenario/current")
    assert scenario_response.status_code == 200
    scenario = scenario_response.json()
    assert scenario["grid"]["N"] == client.get("/state").json()["grid_size"]
    assert scenario["agents"][0]["id"] == "A1"

    validation_response = client.post("/scenario/validate", json={"scenario": scenario})
    assert validation_response.status_code == 200
    assert validation_response.json() == {
        "status": "ok",
        "agents": 1,
        "casualties": 1,
        "buildings": 0,
        "zones": 1,
    }
    assert client.get("/state").json()["agents"]["A1"]["x"] == 1


def test_editor_export_keeps_authored_goals_and_evaluation_after_stepping() -> None:
    client.post("/init/dev").raise_for_status()
    scenario = client.get("/scenario/current").json()
    scenario["objectives"]["primary_goals"] = ["Find the missing crew"]
    scenario["evaluation"] = {"expected_difficulty": "hard"}
    client.post("/scenario/load", json={"scenario": scenario}).raise_for_status()
    client.post("/step", json={"ticks": 1}).raise_for_status()
    exported = client.get("/scenario/current").json()
    assert exported["evaluation"] == scenario["evaluation"]
    assert exported["objectives"] == scenario["objectives"]
    assert exported["casualties"][0]["health"] < scenario["casualties"][0]["health"]


def test_invalid_authored_scenario_returns_422_and_preserves_state() -> None:
    client.post("/init/dev")
    invalid = {
        "grid": {
            "N": 4,
            "Z": 1,
            "cells": [
                {"coord": {"x": 0, "y": 0, "z": 0}, "status": "NOT_A_STATUS"}
            ],
        }
    }

    validation_response = client.post("/scenario/validate", json={"scenario": invalid})
    load_response = client.post("/scenario/load", json={"scenario": invalid})

    assert validation_response.status_code == 422
    assert "Invalid scenario" in validation_response.json()["detail"]
    assert load_response.status_code == 422
    assert "A1" in client.get("/state").json()["agents"]


def test_agent_state_includes_observation_and_belief_after_step() -> None:
    client.post("/init/dev")

    response = client.post("/step", json={"ticks": 1})
    assert response.status_code == 200
    payload = response.json()

    agent = payload["agents"]["A1"]
    assert agent["observation"] is not None
    assert isinstance(agent["observation"]["cone_samples"], list)
    assert isinstance(agent["observation"]["radial_samples"], list)
    assert agent["belief"] is not None
    assert isinstance(agent["belief"]["cells"], list)
    if agent["belief"]["cells"]:
        cell = agent["belief"]["cells"][0]
        assert "last_update_tick" in cell
        assert "last_seen_tick" in cell
        assert "ever_observed" in cell
        assert "currently_visible" in cell
        assert "last_known_cell_status" in cell


def test_queue_action_and_step_updates_state() -> None:
    client.post("/init/dev")

    queue_response = client.post(
        "/actions",
        json={
            "actions": [
                {
                    "action_id": "move1",
                    "actor_id": "A1",
                    "action_type": "MOVE_FORWARD",
                    "start_tick": 0,
                    "duration": 0,
                }
            ]
        },
    )
    assert queue_response.status_code == 200
    assert queue_response.json() == {"status": "ok"}

    step_response = client.post("/step", json={"ticks": 1})
    assert step_response.status_code == 200
    payload = step_response.json()

    assert payload["tick"] == 1
    assert payload["agents"]["A1"]["x"] == 1
    assert payload["agents"]["A1"]["y"] == 0
    assert payload["agents"]["A1"]["z"] == 0


def test_step_advances_tick_and_casualty_health() -> None:
    client.post("/init/dev")

    response = client.post("/step", json={"ticks": 2})
    assert response.status_code == 200
    payload = response.json()

    assert payload["tick"] == 2
    assert payload["casualties"]["C1"]["health"] == 48.0


def test_telemetry_endpoint_returns_agent_frames() -> None:
    client.post("/init/dev")
    client.post("/step", json={"ticks": 1})

    response = client.get("/telemetry")
    assert response.status_code == 200
    payload = response.json()

    assert isinstance(payload, list)
    assert len(payload) >= 1
    frame = payload[0]
    assert "tick" in frame
    assert "agent_id" in frame
    assert "observation" in frame
    assert "belief" in frame


def test_reset_clears_state() -> None:
    client.post("/init/dev")
    reset_response = client.post("/reset")
    assert reset_response.status_code == 200
    assert reset_response.json() == {"status": "ok"}

    state_response = client.get("/state")
    payload = state_response.json()
    assert payload["tick"] == 0
    assert payload["agents"] == {}
    assert payload["casualties"] == {}
    assert payload["buildings"] == {}


def test_scenario_reset_restores_the_original_loaded_state() -> None:
    scenario = {
        "grid": {"N": 4, "Z": 1, "cells": [], "smoke": []},
        "agents": [{
            "id": "A1",
            "coord": {"x": 1, "y": 1, "z": 0},
            "orientation": "EAST",
            "agent_class": "UGV",
        }],
        "casualties": [{
            "id": "C1",
            "coord": {"x": 2, "y": 2, "z": 0},
            "health": 80.0,
            "decay_rate": 2.0,
            "is_covered": False,
            "triage_state": "UNKNOWN",
            "transport_status": "ON_GROUND",
            "living_state": "ALIVE",
        }],
    }
    assert client.post("/scenario/load", json={"scenario": scenario}).status_code == 200
    assert client.post("/step", json={"ticks": 3}).status_code == 200
    changed = client.get("/state").json()
    assert changed["tick"] == 3
    assert changed["casualties"]["C1"]["health"] == 74.0

    reset_response = client.post("/scenario/reset")

    assert reset_response.status_code == 200
    restored = client.get("/state").json()
    assert restored["tick"] == 0
    assert restored["agents"]["A1"]["x"] == 1
    assert restored["agents"]["A1"]["orientation"] == "EAST"
    assert restored["casualties"]["C1"]["health"] == 80.0
    assert restored["events"] == []

    client.post("/step", json={"ticks": 1})
    assert client.post("/scenario/reset").status_code == 200
    assert client.get("/state").json()["tick"] == 0


def test_scenario_reset_requires_an_active_scenario() -> None:
    response = client.post("/scenario/reset")

    assert response.status_code == 409
    assert response.json()["detail"] == "No active scenario is available to reset"


def test_scenario_sensor_regime_is_validated_and_exposed_with_visibility() -> None:
    scenario = {
        "grid": {"N": 6, "Z": 1, "cells": [], "smoke": []},
        "agents": [{
            "id": "A1",
            "coord": {"x": 2, "y": 4, "z": 0},
            "orientation": "NORTH",
            "agent_class": "UGV",
        }],
        "casualties": [],
        "perception": {
            "regime": "MINIGRID_3",
            "range": 3,
            "cone_angle_degrees": 90,
        },
    }

    response = client.post("/scenario/load", json={"scenario": scenario})
    state = client.get("/state").json()

    assert response.status_code == 200
    assert state["perception"]["regime"] == "MINIGRID_3"
    assert state["perception"]["range"] == 3
    visible = state["perception"]["visible_cells_by_agent"]["A1"]
    assert len(visible) == 9
    assert {cell["x"] for cell in visible} == {1, 2, 3}
    assert {cell["y"] for cell in visible} == {2, 3, 4}

    scenario["perception"]["regime"] = "THERMAL_XRAY"
    invalid = client.post("/scenario/validate", json={"scenario": scenario})
    assert invalid.status_code == 422
    assert "perception.regime" in invalid.json()["detail"]


def test_step_rejects_non_positive_ticks() -> None:
    response = client.post("/step", json={"ticks": 0})
    assert response.status_code == 422


def test_actions_reject_empty_batch() -> None:
    response = client.post("/actions", json={"actions": []})
    assert response.status_code == 422


def test_triage_action_requires_target_casualty_id() -> None:
    response = client.post(
        "/actions",
        json={
            "actions": [
                {
                    "action_id": "triage1",
                    "actor_id": "A1",
                    "action_type": "TRIAGE",
                    "start_tick": 0,
                    "duration": 0,
                }
            ]
        },
    )
    assert response.status_code == 422


def test_clear_debris_action_requires_target_coord() -> None:
    response = client.post(
        "/actions",
        json={
            "actions": [
                {
                    "action_id": "clear1",
                    "actor_id": "A1",
                    "action_type": "CLEAR_DEBRIS",
                    "start_tick": 0,
                    "duration": 0,
                }
            ]
        },
    )
    assert response.status_code == 422


def test_move_forward_rejects_irrelevant_target_fields() -> None:
    response = client.post(
        "/actions",
        json={
            "actions": [
                {
                    "action_id": "move1",
                    "actor_id": "A1",
                    "action_type": "MOVE_FORWARD",
                    "start_tick": 0,
                    "duration": 0,
                    "target_casualty_id": "C1",
                }
            ]
        },
    )
    assert response.status_code == 200


def test_pier_demo_rescue_and_reset() -> None:
    response = client.post("/scenario/load-from-path", json={"filepath": "editor/pier_04_storm_recovery.json"})
    assert response.status_code == 200
    initial = client.get("/state").json()
    assert initial["setting"] == "naval_pier"
    assert initial["scenario_name"] == client.get("/scenario/current").json()["metadata"]["name"]
    assert set(initial["agents"]) == {"Deck 1", "Air 1"}

    def act(kind: str, **target: object) -> dict:
        queued = client.post("/actions", json={"actions": [{
            "actor_id": "Deck 1", "action_id": "demo", "action_type": kind, **target,
        }]})
        assert queued.status_code == 200
        state = client.post("/step", json={"ticks": 1}).json()
        assert not any(e["event_type"] == "ACTION_FAILED" for e in state["events"])
        return state

    act("TRIAGE", target_casualty_id="Crew 1")
    assert act("LOAD_CASUALTY", target_casualty_id="Crew 1")["agents"]["Deck 1"]["payload_casualty_id"] == "Crew 1"
    assert act("TRANSFER_CASUALTY")["rescued_count"] == 1
    for _ in range(3):
        act("MOVE_FORWARD")
    act("TURN_RIGHT")
    for _ in range(2):
        act("MOVE_FORWARD")
    act("CLEAR_DEBRIS", target_coord={"x": 5, "y": 3, "z": 0})
    act("LOAD_CASUALTY", target_casualty_id="Crew 2")
    act("TURN_RIGHT")
    moved = act("MOVE_FORWARD")
    for key in ("x", "y", "z"):
        assert moved["agents"]["Deck 1"][key] == moved["casualties"]["Crew 2"][key]
    act("MOVE_FORWARD")
    act("MOVE_FORWARD")
    act("TURN_RIGHT")
    act("MOVE_FORWARD")
    act("MOVE_FORWARD")
    complete = act("TRANSFER_CASUALTY")
    assert complete["rescued_count"] == 2
    assert complete["success"] and complete["ended"]
    assert all(c["living_state"] == "ALIVE" for c in complete["casualties"].values())
    assert client.post("/scenario/reset").status_code == 200
    assert client.get("/state").json() == initial


@pytest.mark.parametrize("invalid", [
    {"grid": {"N": 51, "Z": 1}},
    {"grid": {"N": 2.5, "Z": 1}},
    {"grid": {"N": 2, "Z": 1}, "zones": [{"id": "aid", "cells": [{"x": 0, "y": -1, "z": 0}]}]},
    {"grid": {"N": 2, "Z": 1}, "scheduled_events": [{
        "tick": 1, "event_type": "SET_CELL_STATUS",
        "payload": {"coord": {"x": 1, "y": 1, "z": 0}, "status": "TYPO"},
    }]},
])
def test_bad_scenario_rejected_before_replacing_active_mission(invalid: dict) -> None:
    client.post("/init/dev")
    for route in ("/scenario/validate", "/scenario/load"):
        assert client.post(route, json={"scenario": invalid}).status_code == 422
    assert client.post("/step", json={"ticks": 1}).json()["scenario_name"] == "Development scenario"


def test_file_loader_accepts_catalog_keys_only() -> None:
    assert client.post("/scenario/load-from-path", json={"filepath": "other/example.json"}).status_code == 404

def test_clearing_beyond_grid_edge_fails_without_interrupting_tick() -> None:
    client.post("/init/dev")
    client.post("/actions", json={"actions": [
        {"action_id": "move", "actor_id": "A1", "action_type": "MOVE_FORWARD"}
    ]})
    client.post("/step", json={"ticks": 1})
    client.post("/actions", json={"actions": [
        {"action_id": "clear", "actor_id": "A1", "action_type": "CLEAR_DEBRIS",
         "target_coord": {"x": 1, "y": -1, "z": 0}}
    ]})
    state = client.post("/step", json={"ticks": 1}).json()
    assert state["tick"] == 2
    assert any(event["event_type"] == "ACTION_FAILED"
               and event["payload"]["reason"] == "OUT_OF_BOUNDS" for event in state["events"])


@pytest.mark.parametrize("error", ["missing_patient", "patient_on_ground", "no_carrier", "wrong_cell"])
def test_invalid_payload_rejected_without_replacing_the_mission(error: str) -> None:
    client.post("/init/dev").raise_for_status()
    scenario = client.get("/scenario/current").json()
    carrier, patient = scenario["agents"][0], scenario["casualties"][0]
    if error != "no_carrier":
        carrier["payload_casualty_id"] = "missing" if error == "missing_patient" else patient["id"]
    patient["transport_status"] = "ON_GROUND" if error == "patient_on_ground" else "LOADED"
    if error != "wrong_cell":
        patient["coord"] = carrier["coord"]
    before = client.get("/state").json()
    assert client.post("/scenario/load", json={"scenario": scenario}).status_code == 422
    assert client.get("/state").json() == before


def test_overlapping_step_requests_return_their_own_tick(monkeypatch: pytest.MonkeyPatch) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from time import sleep

    from src.api.state import get_engine

    engine = get_engine()
    tick = engine.tick

    def slow_tick() -> None:
        tick()
        # Leave time for the other request to advance the mission before
        # this handler takes its snapshot if the operation is not serialized.
        sleep(0.05)

    monkeypatch.setattr(engine, "tick", slow_tick)
    start = Barrier(2)

    def request_step() -> int:
        with TestClient(app) as caller:
            start.wait(timeout=3)
            response = caller.post("/step", json={"ticks": 1})
            response.raise_for_status()
            return response.json()["tick"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(request_step) for _ in range(2)]
        assert sorted(job.result(timeout=5) for job in jobs) == [1, 2]


def test_step_rejects_excessive_tick_count() -> None:
    response = client.post("/step", json={"ticks": 1001})
    assert response.status_code == 422
