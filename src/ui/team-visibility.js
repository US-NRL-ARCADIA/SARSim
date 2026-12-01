// The operator sees the union; commands still use the individual observer lists.
const cache = new WeakMap();
const palette = ["#007bb8", "#d65a25", "#148568", "#8652b6", "#ad3973", "#887014"];
export const coordKey = ({ x, y, z }) => `${x},${y},${z}`;

export function teamVisibility(perception) {
  if (!perception || perception.regime === "FULL") return null;
  if (cache.has(perception)) return cache.get(perception);

  const cells = new Map();
  const readings = perception.visible_cells_by_agent || {};
  const observers = Object.keys(readings).sort().map((id, i) => ({
    id, color: palette[i] || `hsl(${Math.round(i * 137.508) % 360}, 65%, 42%)`,
  }));
  for (const observer of observers) {
    for (const coord of readings[observer.id]) {
      const key = coordKey(coord);
      if (!cells.has(key)) cells.set(key, { coord, observers: [] });
      const contributors = cells.get(key).observers;
      if (contributors.at(-1) !== observer) contributors.push(observer);
    }
  }
  const result = { cells, observers };
  cache.set(perception, result);
  return result;
}

export function sensorLegend(visibility) {
  const legend = document.createElement("div");
  legend.className = "sensor-key";
  if (!visibility) { legend.hidden = true; return legend; }
  const label = document.createElement("b");
  label.textContent = "Fields of view";
  legend.append(label);
  for (const { id, color } of visibility.observers) {
    const entry = document.createElement("span");
    const swatch = document.createElement("i");
    swatch.style.backgroundColor = color;
    entry.append(swatch, id);
    legend.append(entry);
  }
  return legend;
}
