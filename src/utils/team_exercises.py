"""Seeded pier exercises for cooperative rescue training and the scenario picker."""

from __future__ import annotations

import random

from .serializer import ScenarioDefinition


def pier_search(seed: int, *, relay: bool = False, size: int = 8) -> ScenarioDefinition:
    """A public list of possible berths; the incident position varies within each lane."""
    if not 6 <= size <= 20:
        raise ValueError("Team exercises require grid widths between 6 and 20")
    rng = random.Random(seed)
    lanes = (1, size - 2)

    def coord(x: int, y: int, z: int = 0) -> dict[str, int]:
        return {"x": x, "y": y, "z": z}

    agents, patients, zones, debris = [], [], [], []
    for i, y in enumerate(lanes, 1):
        agents.append(
            {
                "id": f"Carrier {i}",
                "coord": coord(0, y),
                "agent_class": "UGV",
                "orientation": "EAST",
            }
        )
        if not relay or i == 1:
            agents.append(
                {
                    "id": f"Medic {i}",
                    "coord": coord(size - 3, y, 1),
                    "agent_class": "UAV",
                    "orientation": "EAST",
                }
            )
        covered = relay and i == 2
        xs = (2, 3) if covered else (size - 2, size - 1)
        spot = coord(rng.choice(xs), y)
        if covered:
            debris.append({"coord": spot, "status": "PASSABLE"})
        # A critical patient survives three untreated cycles; even a carrier driving
        # straight toward the correct berth cannot load them in time on an 8x8 pier.
        patients.append(
            {
                "id": f"Crew {i}",
                "coord": spot,
                "health": 90 if covered else 24,
                "decay_rate": 0.8 if covered else 6,
                "is_covered": covered,
                "triage_state": "UNKNOWN",
                "transport_status": "ON_GROUND",
                "living_state": "ALIVE",
            }
        )
        zones.extend(
            [
                {
                    "id": f"Reported berths {i}",
                    "zone_type": "SEARCH_AREA",
                    "cells": [coord(x, y) for x in xs],
                },
                {"id": f"Aid {i}", "zone_type": "FIELD_HOSPITAL", "cells": [coord(0, y)]},
            ]
        )
    mid = size // 2
    structure = [coord(mid, mid, z) for z in (0, 1)]
    key = "pier_medical_relay" if relay else "twin_berth_search"
    return {
        "schema_version": "1.0",
        "metadata": {
            "scenario_id": key,
            "setting": "naval_pier",
            "seed": seed,
            "name": "Pier medical relay" if relay else "Twin berth search",
            "description": (
                "One flying medic searches the outer berths while two carriers clear debris "
                "and bring both crew to aid."
                if relay
                else "Two flying medics must locate and stabilize injured crew at separate berths "
                "before the carriers arrive. Bring both patients back alive."
            ),
        },
        "grid": {
            "N": size,
            "Z": 2,
            "cells": debris + [{"coord": c, "status": "IMPASSABLE"} for c in structure],
            "smoke": [],
        },
        "buildings": [
            {
                "id": "Stores",
                "cells": [{"coord": c, "integrity": 1.0, "collapsed": False} for c in structure],
            }
        ],
        "agents": agents,
        "casualties": patients,
        "zones": zones,
        "objectives": {
            "temporal_constraint": {
                "type": "living_rescue_count",
                "target_count": 2,
                "deadline_cycles": 3 * size + 4,
            }
        },
        "perception": {
            "regime": "MINIGRID_3" if relay else "FOV_CONE",
            "range": 2,
            "cone_angle_degrees": 80,
            "uav_downward_range": 1,
        },
        "scheduled_events": [],
        "evaluation": {"expected_difficulty": "hard"},
    }


def quay_dispatch(seed: int) -> ScenarioDefinition:
    """Paired hidden berths: a scout report tells one carrier which fork to take."""
    scenario = pier_search(seed, size=9)
    north = random.Random(seed).choice([True, False])
    scenario["metadata"].update(
        scenario_id="forked_quay_dispatch",
        name="Forked quay dispatch",
        description="Only one berth has a patient. Survey both reported berths, then send the "
        "carrier down the correct fork and back to the clinic within 22 cycles.",
    )
    scenario["agents"] = [
        {"id": name, "agent_class": role, "orientation": "EAST", "coord": {"x": x, "y": y, "z": z}}
        for name, role, x, y, z in [
            ("Carrier", "UGV", 0, 4, 0),
            ("Air north", "UAV", 5, 1, 1),
            ("Air south", "UAV", 5, 7, 1),
        ]
    ]
    patient = scenario["casualties"][0]
    patient.update(coord={"x": 6, "y": 1 if north else 7, "z": 0}, health=98, decay_rate=0.2)
    scenario["casualties"] = [patient]
    scenario["zones"] = [
        {"id": "Clinic", "zone_type": "FIELD_HOSPITAL", "cells": [{"x": 0, "y": 4, "z": 0}]},
        {
            "id": "Reported berths",
            "zone_type": "SEARCH_AREA",
            "cells": [{"x": 6, "y": y, "z": 0} for y in (1, 7)],
        },
    ]
    scenario["objectives"]["temporal_constraint"].update(target_count=1, deadline_cycles=22)
    return scenario
