// Local, low-poly rescue equipment. Each asset fits inside one simulation cell;
// model north is -Z.
import * as THREE from "/ui/vendor/three.module.js";

const paint = color => new THREE.MeshStandardMaterial({ color, roughness: 0.72, metalness: 0.12 });
const palette = () => ({
  hull: paint(0x294c61), steel: paint(0x849aa6), white: paint(0xeaf1ed),
  orange: paint(0xf47c29), rubber: paint(0x182a33), glass: paint(0x183c50),
});

function part(parent, geometry, material, x, y, z) {
  const mesh = new THREE.Mesh(geometry, material);
  mesh.position.set(x, y, z);
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  parent.add(mesh);
  return mesh;
}
function box(parent, material, w, h, d, x, y, z) {
  return part(parent, new THREE.BoxGeometry(w, h, d), material, x, y, z);
}
function cylinder(parent, material, r, height, x, y, z) {
  return part(parent, new THREE.CylinderGeometry(r, r, height, 12), material, x, y, z);
}

// Orange flotation litter and bright securing straps distinguish a loaded unit.
function litter(group, m, y, z) {
  box(group, m.orange, 0.30, 0.085, 0.46, 0, y, z);
  for (const dz of [-0.12, 0.12]) box(group, m.white, 0.31, 0.018, 0.04, 0, y + 0.05, z + dz);
}

export function deckCarrier(agent) {
  const group = new THREE.Group(), m = palette();
  // Low patient bed aft; raised cab and a white windshield frame forward.
  box(group, m.hull, 0.53, 0.19, 0.76, 0, 0, 0);
  box(group, m.steel, 0.51, 0.045, 0.49, 0, 0.12, 0.11);
  box(group, m.white, 0.45, 0.19, 0.28, 0, 0.17, -0.24);
  box(group, m.glass, 0.36, 0.095, 0.025, 0, 0.175, -0.388);
  box(group, m.orange, 0.44, 0.03, 0.08, 0, 0.28, -0.27);
  for (const side of [-1, 1]) {
    box(group, m.rubber, 0.15, 0.20, 0.79, side * 0.32, -0.08, 0);
    box(group, m.hull, 0.16, 0.06, 0.75, side * 0.32, 0.045, 0);
    for (const z of [-0.25, 0, 0.25]) {
      cylinder(group, m.steel, 0.083, 0.018, side * 0.4, -0.075, z).rotation.z = Math.PI / 2;
    }
    box(group, m.white, 0.031, 0.085, 0.44, side * 0.22, 0.17, 0.13);
  }
  if (agent.payload_casualty_id) litter(group, m, 0.205, 0.12);
  return group;
}

export function rescueQuad(agent) {
  const group = new THREE.Group(), m = palette();
  const fuselage = part(group, new THREE.SphereGeometry(0.22, 14, 8), m.white, 0, 0.01, 0);
  fuselage.scale.set(0.82, 0.61, 1.22);
  box(group, m.orange, 0.15, 0.06, 0.14, 0, 0.096, -0.14);
  cylinder(group, m.glass, 0.078, 0.08, 0, -0.09, -0.14);
  for (const side of [-1, 1]) {
    box(group, m.hull, 0.75, 0.045, 0.066, 0, 0.03, 0).rotation.y = side * Math.PI / 4;
    box(group, m.steel, 0.033, 0.14, 0.05, side * 0.14, -0.13, 0);
    box(group, m.hull, 0.045, 0.04, 0.38, side * 0.14, -0.20, 0);
    for (const end of [-1, 1]) {
      const x = side * 0.27, z = end * 0.27;
      const guard = part(group, new THREE.TorusGeometry(0.145, 0.019, 6, 20),
        end < 0 ? m.orange : m.hull, x, 0.05, z);
      guard.rotation.x = Math.PI / 2;
      box(group, m.rubber, 0.24, 0.02, 0.037, x, 0.065, z).rotation.y = side * end * 0.55;
    }
  }
  if (agent.payload_casualty_id) litter(group, m, -0.24, 0);
  return group;
}

// Scenery sits outside the playable surface. The grid stays the source of truth.
export function pierBase(size) {
  const group = new THREE.Group(), edge = size / 2;
  const steel = paint(0x364e59), rubber = paint(0x26343a), stripe = paint(0xf0bd55);
  box(group, steel, size + 0.28, 0.44, size + 0.28, 0, -0.28, 0);
  for (const side of [-1, 1]) {
    box(group, stripe, 0.065, 0.018, size + 0.14, side * (edge + 0.07), -0.047, 0);
    for (let i = 0.5; i < size; i += 2) {
      box(group, rubber, 0.17, 0.35, 0.38, side * (edge + 0.16), -0.28, i - edge);
    }
  }
  const water = part(group, new THREE.PlaneGeometry(size * 7, size * 7), paint(0x265d6a), 0, -0.52, 0);
  water.rotation.x = -Math.PI / 2;
  water.castShadow = false;
  // Short, low-contrast wave crests give the water scale without animation.
  const crests = [];
  for (let row = -10; row <= 10; row++) {
    for (let col = -8; col <= 8; col++) {
      const x = col * 2.15 + Math.sin(row * 8.4 + col), z = row * 1.2 + Math.cos(col * 6.7);
      if (Math.abs(x) < edge + 1 && Math.abs(z) < edge + 1) continue;
      crests.push(x, -0.51, z, x + 0.48, -0.51, z + 0.045);
    }
  }
  const waves = new THREE.BufferGeometry();
  waves.setAttribute("position", new THREE.Float32BufferAttribute(crests, 3));
  group.add(new THREE.LineSegments(waves,
    new THREE.LineBasicMaterial({color: 0xb4dde1, opacity: 0.25, transparent: true})));
  return group;
}
