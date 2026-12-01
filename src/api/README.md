# src/api

Owns transport, request/response models, serialization, and API-facing engine/session access.

## Module ownership

- `models.py`: Pydantic API models
- `serializers.py`: engine-to-API translation helpers
- `state.py`: current engine instance management and scenario loading helpers
- `scenarios.py`: API-facing scenario seeding helpers
- `server.py`: FastAPI app and route definitions

## Rules

- Keep simulation rules out of this package.
- Translate API requests into core actions.
- Serialize core state into stable response models.
- Expose scenario loading, telemetry, and event-streaming behavior without moving simulation rules into the API layer.
- If behavior is wrong, inspect `src/core/` first.

## Loading a scenario

Use a catalog key from `GET /scenarios` with `POST /scenario/load-from-path`.
For a local file, send its contents as `{"scenario": ...}` to
`POST /scenario/validate` or `POST /scenario/load`. Authored grids accept
integer widths of 1–50 and 1–10 levels. Validation checks coordinates and
scheduled smoke or terrain changes before the active mission is replaced.

Requests that read or change the live mission run one at a time. A step response
contains the state produced by that request. The event stream follows the new
mission when a client loads or resets a scenario.
