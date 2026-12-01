# Trained SARSim agents

The bundled cooperative **team_rescue** checkpoint is packaged in
`src/rl/checkpoints/team_rescue.json`. It stores a learned Q table, runs on
CPU, and issues an order for each responder on the same simulation tick.
Selecting **Cooperative rescue team** in RL training saves new team checkpoints
here as JSON. **Single-carrier DQN** retains the MLX format below.

Bundled DQNs live alongside the team policy in `src/rl/checkpoints/`. Local
training saves to this directory in a checkout or `~/.sarsim/agents/` when
installed from a wheel. Each agent consists of:

- `<name>.safetensors` — MLX network weights
- `<name>.json` — architecture, training, and evaluation metadata

Checkpoints can be selected in the **RL training** tab and run against a loaded
scenario of any board size when their metadata names the `egocentric-local-v2`
observation contract. Training uses Apple MLX/Metal on Apple Silicon and a
utilitarian reward: living rescues dominate reward, casualty deaths carry an
equal negative penalty, body recovery has only small value, and time plus
aggregate health loss are penalized.

The board-independent DQN receives a fixed 9×9 agent-relative partial view plus
planner guidance and can learn to accept or override that guidance based on
long-term casualty utility. Board edges and unknown cells are explicit, so the
network shape does not change with the global map dimensions. Legacy
`global-grid-v1` checkpoints remain loadable only on their training board size.
Its compact policy actions are `MOVE_FORWARD`, `TURN_LEFT`, `TURN_RIGHT`,
`INTERACT`, and `WAIT`. `INTERACT` resolves against simulator state to clear a
covered casualty, load/retrieve an adjacent casualty, breach an obstacle, or
transfer a payload to a field hospital. Contextually impossible actions are
masked during deployment.
