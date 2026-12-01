import assert from "node:assert/strict";
import test from "node:test";
import { teamVisibility } from "../../src/ui/team-visibility.js";

test("team footprint preserves observers, overlap and sensor levels", () => {
  const deck = { x: 2, y: 3, z: 0 };
  const air = { ...deck, z: 1 };
  const groundOnly = { x: 1, y: 3, z: 0 };
  const view = teamVisibility({ regime: "FOV_CONE", visible_cells_by_agent: {
    Quad: [air, deck], Carrier: [deck, groundOnly, deck],
  } });
  const ids = key => view.cells.get(key).observers.map(o => o.id);
  assert.equal(view.cells.size, 3);
  assert.deepEqual(ids("2,3,0"), ["Carrier", "Quad"]);
  assert.deepEqual(ids("2,3,1"), ["Quad"]);
  assert.deepEqual(ids("1,3,0"), ["Carrier"]);
  assert.notEqual(view.observers[0].color, view.observers[1].color);
});

test("only current readings count; full view has no mask", () => {
  const scan = visible => ({ regime: "MINIGRID_3", visible_cells_by_agent: { A: visible } });
  assert.equal(teamVisibility(scan([{ x: 0, y: 0, z: 0 }])).cells.size, 1);
  assert.equal(teamVisibility(scan([])).cells.size, 0);
  assert.equal(teamVisibility({ regime: "FULL" }), null);
});
