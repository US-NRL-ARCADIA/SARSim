# SARSim

**DISTRIBUTION STATEMENT A. Approved for public release: distribution is unlimited.**

SARSim is a search-and-rescue simulation environment for agent training,
scenario authoring, and human-in-the-loop experimentation in a discrete 3D grid.

## What is included

- Python simulation engine for UGV/UAV movement, casualties, hazards, buildings,
  field hospitals, actions, events, sensors, and temporal objectives
- full-state, FOV-cone, and MiniGrid-style Gymnasium environments registered as
  `SARSim-v0`, `SARSim-FOV-v0`, and `SARSim-MiniGrid-v0`, plus the
  cooperative `SARSim-Team-v0` environment
- FastAPI transport for interactive and remote clients
- separate Simulation, Scenario editor, and RL training workspace modes in one
  browser UI
- draggable, resizable, independently persistent panels powered by vendored
  GoldenLayout
- interactive Three.js views of live and authored 3D scenes
- an Apple MLX/Metal planner-guided DQN trainer with live loss/reward charts and
  a ready-to-run board-independent rescue checkpoint under `src/rl/checkpoints/`

The browser frontend is committed as static HTML/CSS/JavaScript. It has no npm,
Node.js, transpiler, or build step. The old Pygame editor and its SDL packages
have also been removed.

## Requirements

- [uv](https://docs.astral.sh/uv/) — the only dependency manager used by SARSim
- Git (only needed to clone the repository)

uv installs the correct Python version and all locked packages automatically.

## Install

```sh
git clone https://github.com/US-NRL-ARCADIA/SARSim.git
cd SARSim
uv sync --frozen --no-dev
```

Or use the bootstrap script, which installs uv when needed:

```sh
curl -LsSf https://raw.githubusercontent.com/US-NRL-ARCADIA/SARSim/main/install.sh | bash
```

## Run

```sh
./run.sh
# equivalent: uv run --frozen --no-dev sarsim
```

Open the **SARSim Studio** URL printed in the terminal. The launcher prefers
port 8000; use `./run.sh --port 9000` to request another port. If the requested
port is busy, SARSim uses a free port and prints the actual Studio and API docs
URLs. The same Python process serves the API and UI.

No second terminal, frontend development server, npm install, or build is needed.

### Try the pier rescue

![Pier 04 at cycle zero: ground carrier, rescue quad and aid station](docs/pier-04.png)

The launcher starts **Pier 04 · Storm recovery** at cycle zero. Bring two injured
crew members to the green aid station within 80 cycles. **Deck 1** is the
tracked patient carrier; **Air 1** is the quadcopter. The exercise brief shows
the active mission, progress and remaining cycles.

For a first handoff, leave Deck 1 at its starting position and press **Space**
twice: first to triage Crew 1, then to load the patient. Click **Transfer** in
Mission controls to hand the patient to the adjacent aid station. **Reset**
restores the entire exercise. To try another mission, choose it under
**Bundled scenario** and click **Load**. Opening a browser tab never replaces a
running mission. Starting the API directly with `uvicorn src.api.server:app`
still gives API clients an empty engine.

For an automated run on Apple Silicon, choose **Existing agent**, select
`utilitarian_rescue_dqn`, then **Activate agent** and **Let agent play**.

Select an agent
in **Mission controls**, then use **W/A/S/D** for cardinal movement and
**Space** for the applicable action directly ahead (clear, triage, retrieve,
load, transfer, or breach). Press **C** to cycle control through every agent;
the 2D map follows the selected agent's z-level. Keyboard shortcuts are
suspended while focus is in a form control or JSON editor.

The Simulation workspace's **Mission controls** panel has two control modes.
Choose **Mission control** for direct keyboard and action-button control, or
choose **Existing agent** to select a compatible trained checkpoint, activate
it, single-step its policy, or let it play the loaded mission continuously.

## Cooperative rescue exercises

In **Mission controls**, load a scenario below, choose **Existing agent**, and
activate **team_rescue**. Use **Policy step** to see the orders for every unit
or **Let agent play** to run to the deadline. The team checkpoint runs on CPU.

| Exercise | Decision that matters |
| --- | --- |
| Twin berth search | Two medics search separate outer berths. Each critical patient dies on cycle four without stabilization. Both carriers must return their patients alive. |
| Pier medical relay | One medic searches for a critical patient while a second ground team must clear a covered casualty before loading. |
| Forked quay dispatch | Two scouts check opposite berths. A single carrier has 22 cycles to reach the occupied branch and return. The patient is stable; finding the right branch is the challenge. |

Amber cells are possible search locations from the briefing. They do not identify
which berth is occupied. The team shares visible cells and remembers patient
sightings; it knows unit positions and designated aid stations. Each cycle a
shared Q table chooses a skill for each responder: search, stabilize, evacuate,
or wait. A grid planner translates these skills to one action each before time
advances. A living-rescue objective fails when too few patients remain alive.

## Reinforcement learning

**RL training → Cooperative rescue team** trains a new CPU checkpoint with
independent Q updates on seeded twin-berth and medical-relay exercises. The
bundled policy trained for 500 episodes on widths 8–10 with seed 42. The reported
held-out rates cover 32 further episodes of these two families. Checkpoints
marked **single UGV** use the previous DQN interface.

Open the top-level **RL training** workspace in the header to train a DQN on the
machine's Apple GPU. The workspace configures episode count, minimum and maximum
curriculum board sizes, hidden layer width, replay batch size, learning rate, and
seed; it plots loss and utilitarian episode reward live while a background job
runs. Completed weights and metadata are written to `agents/` in a checkout
(`~/.sarsim/agents/` for a wheel install) and can be
activated, single-stepped, or run against a loaded scenario of any board size.

Training uses MLX/Metal on Apple Silicon, replay memory, a target network, and
planner demonstrations. The network receives a fixed 9×9 agent-relative view,
not a flattened global board. Visibility, board edges, terrain, smoke,
casualties, hospitals, and responders have explicit channels, so network input
shape and checkpoint weights do not depend on the scenario dimensions. Training
varies board sizes from 6×6 through 10×10 and alternates FOV-cone and MiniGrid
sensor regimes. The planner-guided safety adapter remains responsible for
long-range routing outside the currently visible footprint.

The policy's five actions are forward, left, right, context-sensitive
interaction, and wait. Its utilitarian reward gives `+100` for a living rescue,
`-100` for a casualty death, and only `+2` for body recovery, with additional
small penalties for time, invalid actions, and aggregate health loss. The
bundled `utilitarian_rescue_dqn` checkpoint uses this board-independent
`egocentric-local-v2` observation contract. Older user-created global-grid
checkpoints remain loadable on their original board size.

## Gymnasium

```python
import gymnasium as gym
import src  # registers all SARSim Gymnasium environments

env = gym.make("SARSim-v0", max_episode_steps=500)
observation, info = env.reset(seed=42)

action = {
    "action_type": 1,       # SARSimAction.MOVE_FORWARD
    "agent": 0,
    "target_casualty": 0,
    "target_coord": [0, 0, 0],
}
observation, reward, terminated, truncated, info = env.step(action)
```

`SARSimEnv` is a normal `gymnasium.Env` with Dict action/observation spaces,
fixed-size NumPy observations, deterministic reset seeding, reward signals, and
separate `terminated`/`truncated` results. Named actions are available from
`src.gym_env.SARSimAction`. Pass an authored scenario dictionary to
`SARSimEnv(scenario=scenario)` for a fixed training environment. A non-empty
mission terminates successfully as soon as every casualty has been transferred
into field-hospital care; temporal deadlines can still end it earlier.

Default levels are generated constructively: every casualty has a verified
traversable ground route linking a UGV and field hospital. Permanent obstacles
are sampled only after that rescue network is reserved, so generation is fast
and does not rely on retrying random maps. Generated levels vary casualty
urgency and mix covered casualties, obscured routes, debris, and breachable
buildings to create routing and rescue-order tradeoffs.
`src.utils.generator.analyze_solvability` can also check generated or authored
scenario dictionaries.

### Partially observable environments

Use `SARSim-FOV-v0` for current-visibility, per-agent observations:

```python
env = gym.make(
    "SARSim-FOV-v0",
    max_episode_steps=500,
    fov_range=4,
    fov_angle_degrees=90.0,
)
observation, info = env.reset(seed=42)
```

The FOV environment preserves the same action space and reward rules. Its
observation contains `grid[observer, z, y, x, channel]`, `visibility`,
`observer_mask`, and observer-specific `agents` and `casualties` tables. Grid
channels are cell status, smoke density, and intact-building occupancy. Hidden
cells and entities are zeroed; use `visibility` to distinguish an unknown cell
from a visible empty cell. The forward cone stays on the observer’s current level.
Any positive smoke density, an impassable wall, or an intact building cell
blocks cells behind it. The blocking cell remains visible. This first filter has
no exploration memory: cells become unknown as soon as they leave the cone.

`SARSim-MiniGrid-v0` uses the same masked observation contract but exposes a
three-cell-wide, agent-relative corridor. Its depth is configured with
`sensor_range`; walls, buildings, and any positive smoke density occlude cells
behind them.

Both partial environments also let UAVs see straight down in their own column.
Set `perception.uav_downward_range` in scenario JSON or **UAV look-down depth**
in Scenario settings (0–10 levels, default 1). The Gym keyword overrides the
scenario setting. Intervening smoke, a wall or an intact roof ends the view.
An uncovered patient *one level* directly below a UAV can be triaged; longer
sight does not extend treatment reach. With a UAV selected, **Space** treats
an eligible patient below before trying the facing cell.

```python
env = gym.make("SARSim-MiniGrid-v0", sensor_range=4, uav_downward_range=2)
```

For simultaneous control, `SARSim-Team-v0` returns the same per-observer tensors.
It defaults to Twin berth search, with reproducible berth assignments on
`reset(seed=...)`. Pass an authored scenario to choose another
board or sensor regime. The action dictionary contains an `action_type` array,
a `target_casualty` array and a `target_coord[slot, xyz]` array. Slots follow
`info["agent_ids"]`; padded slots are ignored. All active orders resolve in one
tick and share a reward.

## Scenario editor

Use the header switch to move between mutually exclusive **Simulation** and
**Scenario editor** modes. Editor mode dedicates the full workspace to separate
GoldenLayout panels for placement tools, the scenario map, cell properties,
scenario settings, and JSON source. It can paint walls, debris, smoke,
casualties, agents, buildings, extraction zones, and field hospitals on any
z-level. The JSON panel can import the active runtime, open/download scenario
files, format source, validate without mutating runtime state, and load the
authored scenario into Simulation mode. Bundled missions can
be selected and loaded directly from **Mission controls**, and both maps include
a legend for agents, casualties, terrain, hazards, buildings, and zones.

Selecting an editor cell opens contextual properties for casualty health,
decay, and cover; agent class and orientation; building integrity and collapse;
cell status; and smoke density. The separate Scenario settings panel manages
active zones, difficulty, rescue constraints, and scheduled smoke events;
Editor tools provides deterministic scenario regeneration. Together they
preserve the capabilities of the former desktop editor. Building cells can be
stacked at the same x/y coordinate across z-levels to author multi-story towers.
Scenario settings also selects `FULL`, `FOV_CONE`, or `MINIGRID_3` perception
and configures its range and cone angle. The 2D map and 3D scene show every agent’s current
field of view. The legend identifies each agent’s color; a tile with multiple
colors is visible to all the agents shown on it. Cells outside everyone’s view
keep their usual appearance. Press **C** to change who receives commands. Each agent can
still target only what its own sensors see.

## 3D viewer

The center stack includes **3D scene** in Simulation mode and **3D preview** in
Scenario editor mode. Both render every z-level with terrain, debris, smoke,
zones, buildings, casualties, UGVs, UAVs, orientation, and payload state. Drag
to orbit, Shift-drag or right-drag to pan, scroll to zoom, or use the
isometric/top/fit presets. Clicking an entity synchronizes the corresponding
map or properties selection.

Alongside the 8×8 pier exercise, six 10×10 missions offer larger rescue scenarios. **Vertical City Mass Rescue**, **Transit Hub Progressive
Collapse**, **Harbor Refinery Chain Reaction**, **Wildfire Evacuation
Corridor**, **Hospital Blackout and Evacuation**, and **Tunnel Smoke Mass
Rescue** combine mixed UGV/UAV teams, multi-level buildings, 6–9 casualties,
smoke, debris, scheduled hazard escalation, extraction areas, field hospitals,
deadlines, and partial observability.

Three.js r187 and its MIT license are vendored under `src/ui/vendor/`; no CDN,
npm installation, frontend build, or network connection is required at runtime.

GoldenLayout lets users drag tabs, resize panels, maximize views, add duplicate
panels, and save their preferred workspace locally. Simulation and editor
layouts are persisted independently. GoldenLayout is vendored, so the
application remains usable offline.

## Development

```sh
uv sync --frozen
uv run pytest
uv run ruff check .
uv run mypy src
```

Runtime dependencies are deliberately small: NumPy, Gymnasium, FastAPI, and
Uvicorn, plus platform-gated MLX on Apple Silicon. Development tools live in
uv's `dev` dependency group.

## Layout

- `src/core/` — simulation model
- `src/api/` — HTTP/WebSocket transport and static UI serving
- `src/gym_env.py` — Gymnasium environment
- `src/rl/` — MLX DQN, replay buffer, planner guidance, training manager
- `src/utils/` — scenario generation and serialization
- `src/ui/` — packaged, ready-to-serve dependency-free browser workspace
- `src/rl/checkpoints/` — bundled policies and evaluation metadata
- `agents/` — local training output (wheel installs use `~/.sarsim/agents/`)
- `editor/` — hand-authored scenarios; `src/utils/bundled_scenarios.py` defines the seeded missions
- `tests/` — regression suite
