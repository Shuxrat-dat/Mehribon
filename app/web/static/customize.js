// 3D-конструктор торта. Все модели строятся кодом: GLB-файлы не нужны.
// Единица сцены = 10 см. Координаты украшений x, z — доли радиуса верхнего яруса.

const editor = document.getElementById("editor");
const stage = document.getElementById("stage");

// что можно выбрать сейчас: названия и доступность задаются в админке
const catalog = JSON.parse(document.getElementById("catalog").textContent);
const available = (kind) => Object.fromEntries(
  catalog.options.filter((o) => o.kind === kind).map((o) => [o.key, o.name]));
const SHAPES = available("shape");
const SIZES = available("size");
const TIER_NAMES = available("tiers");
const TIERS = { 1: [1], 2: [1, 0.68], 3: [1, 0.72, 0.48] };
const { custom: CUSTOM_COLOR, ...COLORS } = available("color");
const COATINGS = available("coating");
const CANDLES = available("candle");
const ITEM_NAMES = available("item");
const ITEM_GROUPS = {
  Mevalar: ["strawberry", "raspberry", "blueberry", "cherry", "kiwi", "banana"],
  Shokolad: ["ball", "curl", "choco_heart", "shard"],
  Bezaklar: ["flower", "pearls", "sprinkles", "macaron", "rosette", "leaf", "topper"],
};
const POSITIONS = available("position");
const FONTS = available("font");
const MAX_CANDLES = 30;
const MAX_ITEMS = 60;

const DEFAULT = {
  shape: "round", size: 20, height: 10, tiers: 1, color: "#fbf4e8", coating: "smooth",
  glaze: "#5a3321", candles: [], items: [],
  text: {
    value: "", pos: "center", font: "Great Vibes", color: "#b3122f", size: 80,
    // табличка по умолчанию из белого шоколада: на ней читается тёмный текст
    bold: false, slant: 0, align: "center", spacing: 0, outline: "", plaque: "#e5cfa8",
  },
};
const KEY = `cake-design-${editor.dataset.product}`;
const copy = (value) => JSON.parse(JSON.stringify(value));
// сохранённое могло остаться от старой версии: недостающее берётся из DEFAULT
const complete = (value) => ({ ...copy(DEFAULT), ...value, text: { ...DEFAULT.text, ...value?.text } });

// то, что кондитеры больше не делают, заменяется первым доступным или убирается
function fit(design) {
  const first = (names, value) => (value in names ? value : Object.keys(names)[0]);
  design.shape = first(SHAPES, design.shape);
  design.size = Number(first(SIZES, design.size));
  design.tiers = Number(first(TIER_NAMES, design.tiers));
  design.coating = first(COATINGS, design.coating);
  if (!(design.color in COLORS) && !CUSTOM_COLOR) design.color = Object.keys(COLORS)[0];
  if (!(design.glaze in COLORS) && !CUSTOM_COLOR) design.glaze = Object.keys(COLORS)[0];
  design.candles = design.candles.filter((c) => c.type in CANDLES);
  design.items = design.items.filter((i) => i.type in ITEM_NAMES);
  design.text.pos = first(POSITIONS, design.text.pos);
  design.text.font = first(FONTS, design.text.font);
  return design;
}

let state = copy(DEFAULT);
try {
  // дизайн из ссылки (корзина, кабинет, админка) важнее черновика в браузере
  const saved = catalog.design ?? JSON.parse(localStorage.getItem(KEY));
  if (saved && TIERS[saved.tiers]) state = complete(saved);
} catch {}
state = fit(state);
let history = [JSON.stringify(state)];
let step = 0;
let tab = "shape";
let selected = null; // { list: "items" | "candles", index }
const draft = { type: Object.keys(CANDLES)[0], color: "#f4b6c2", height: 6, count: 1, digit: "1" };

function fail(error) {
  console.error(error);
  document.getElementById("fallback").hidden = false;
}

let THREE, OrbitControls, RoomEnvironment, renderer;
try {
  THREE = await import("three");
  ({ OrbitControls } = await import("three/addons/controls/OrbitControls.js"));
  ({ RoomEnvironment } = await import("three/addons/environments/RoomEnvironment.js"));
  renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
} catch (error) {
  fail(error);
  throw error;
}
renderer.setPixelRatio(Math.min(devicePixelRatio, matchMedia("(max-width: 767px)").matches ? 1.5 : 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 0.9;
stage.prepend(renderer.domElement);

const scene = new THREE.Scene();
scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture;
scene.environmentIntensity = 0.55;
const camera = new THREE.PerspectiveCamera(35, 1, 0.1, 100);
const controls = new OrbitControls(camera, renderer.domElement);
controls.enableDamping = true;
controls.minDistance = 2.5;
controls.maxDistance = 14;
controls.maxPolarAngle = Math.PI * 0.52;
controls.autoRotateSpeed = 3;

const sun = new THREE.DirectionalLight(0xfff2e0, 1.6);
sun.position.set(3, 6, 4);
sun.castShadow = true;
sun.shadow.mapSize.set(1024, 1024);
Object.assign(sun.shadow.camera, { left: -3, right: 3, top: 4, bottom: -3 });
sun.shadow.bias = -0.0005;
scene.add(sun);

const mat = (color, options = {}) => new THREE.MeshStandardMaterial({ color, roughness: 0.55, ...options });
const shiny = (color, options = {}) => new THREE.MeshPhysicalMaterial({ color, roughness: 0.18, clearcoat: 1, ...options });
const gold = () => mat("#d9ad55", { metalness: 1, roughness: 0.28 });
const mesh = (geometry, material, x = 0, y = 0, z = 0) => {
  const object = new THREE.Mesh(geometry, material);
  object.position.set(x, y, z);
  object.castShadow = object.receiveShadow = true;
  return object;
};
const sphere = (r, material, x, y, z) => mesh(new THREE.SphereGeometry(r, 18, 12), material, x, y, z);
const cylinder = (r, h, material, x, y, z) => mesh(new THREE.CylinderGeometry(r, r, h, 24), material, x, y, z);

// подставка и пол, на который падает тень
const plate = mesh(new THREE.CylinderGeometry(1.75, 1.85, 0.08, 64), mat("#c9a566", { roughness: 0.35, metalness: 0.6 }), 0, -0.04);
const floor = new THREE.Mesh(new THREE.PlaneGeometry(30, 30), new THREE.ShadowMaterial({ opacity: 0.18 }));
floor.rotation.x = -Math.PI / 2;
floor.position.y = -0.09;
floor.receiveShadow = true;
scene.add(plate, floor);

/* ---------- форма ---------- */

// контур яруса в координатах shape: +y в сцене смотрит назад, -y — на зрителя
function outline(r) {
  const shape = new THREE.Shape();
  if (state.shape === "round") shape.absarc(0, 0, r, 0, Math.PI * 2);
  else if (state.shape === "square") {
    const a = r * 0.9, c = r * 0.14;
    shape.moveTo(-a + c, -a);
    shape.lineTo(a - c, -a);
    shape.quadraticCurveTo(a, -a, a, -a + c);
    shape.lineTo(a, a - c);
    shape.quadraticCurveTo(a, a, a - c, a);
    shape.lineTo(-a + c, a);
    shape.quadraticCurveTo(-a, a, -a, a - c);
    shape.lineTo(-a, -a + c);
    shape.quadraticCurveTo(-a, -a, -a + c, -a);
  } else {
    for (let i = 0; i <= 120; i++) {
      const t = (i / 120) * Math.PI * 2;
      const x = 16 * Math.sin(t) ** 3;
      const y = 13 * Math.cos(t) - 5 * Math.cos(2 * t) - 2 * Math.cos(3 * t) - Math.cos(4 * t);
      shape[i ? "lineTo" : "moveTo"]((x * r) / 15.5, ((y + 2.5) * r) / 15.5);
    }
  }
  return shape;
}

function slab(shape, height, material, bevel = 0.04) {
  const geometry = new THREE.ExtrudeGeometry(shape, {
    depth: Math.max(height - bevel * 2, 0.01), bevelThickness: bevel, bevelSize: bevel,
    bevelOffset: -bevel, bevelSegments: 4, curveSegments: 64,
  });
  geometry.translate(0, 0, bevel);
  geometry.rotateX(-Math.PI / 2);
  return mesh(geometry, material);
}

// точки по краю в сцене, равномерно по длине
const rim = (shape, count) => shape.getSpacedPoints(count).slice(0, count).map((p) => new THREE.Vector2(p.x, -p.y));

// рельеф покрытия: рисуется на canvas, поэтому текстуры не скачиваются
const bumps = {};
function bump(kind) {
  if (bumps[kind]) return bumps[kind];
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 256;
  const g = canvas.getContext("2d");
  g.fillStyle = "#808080";
  g.fillRect(0, 0, 256, 256);
  if (kind === "buttercream") {
    for (let y = 0; y < 256; y += 26) {
      g.strokeStyle = "#d8d8d8";
      g.lineWidth = 13;
      g.beginPath();
      for (let x = 0; x <= 256; x += 8) g.lineTo(x, y + Math.sin((x / 256) * Math.PI * 4) * 5);
      g.stroke();
    }
  } else {
    for (let i = 0; i < 2600; i++) {
      const v = Math.random() < 0.5 ? 40 : 220;
      g.fillStyle = `rgba(${v},${v},${v},.55)`;
      g.beginPath();
      g.arc(Math.random() * 256, Math.random() * 256, 1 + Math.random() * 4, 0, 7);
      g.fill();
    }
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(1.2, 1.2);
  return (bumps[kind] = texture);
}

function coatingMaterial() {
  if (state.coating === "glaze") return shiny(state.glaze);
  const material = mat(state.color, { roughness: state.coating === "smooth" ? 0.42 : 0.65 });
  if (state.coating === "buttercream" || state.coating === "textured") {
    material.bumpMap = bump(state.coating);
    material.bumpScale = 3;
  }
  return material;
}

function tierDetails(group, shape, bottom, height) {
  const top = bottom + height;
  const length = shape.getLength();
  if (state.coating === "ruffled") {
    const points = rim(shape, Math.round(length / 0.1));
    const rows = Math.floor((height - 0.1) / 0.12);
    const ruffles = new THREE.InstancedMesh(new THREE.SphereGeometry(0.075, 12, 8), mat(state.color, { roughness: 0.6 }), points.length * rows);
    for (let row = 0; row < rows; row++) {
      points.forEach((p, i) => ruffles.setMatrixAt(row * points.length + i,
        new THREE.Matrix4().makeScale(1, 0.75, 1).setPosition(p.x, bottom + 0.08 + row * 0.12 + (i % 2) * 0.02, p.y)));
    }
    ruffles.castShadow = true;
    group.add(ruffles);
  }
  if (state.coating === "drip") {
    const material = shiny(state.glaze);
    const cap = slab(shape, 0.05, material, 0.02);
    cap.position.y = top - 0.025;
    group.add(cap);
    rim(shape, Math.round(length / 0.17)).forEach((p, i) => {
      const drop = Math.min(height * 0.85, 0.12 + ((i * 7919) % 13) * 0.035);
      group.add(mesh(new THREE.CapsuleGeometry(0.04, drop, 4, 10), material, p.x, top - drop / 2 - 0.03, p.y));
    });
  }
  // кремовый бортик снизу яруса
  const beads = rim(shape, Math.round(length / 0.11));
  const border = new THREE.InstancedMesh(new THREE.SphereGeometry(0.055, 12, 8), mat(state.color), beads.length);
  beads.forEach((p, i) => border.setMatrixAt(i, new THREE.Matrix4().setPosition(p.x, bottom + 0.03, p.y)));
  group.add(border);
}

const radius = () => state.size / 20;
const topRadius = () => radius() * TIERS[state.tiers].at(-1);
const tierHeight = () => state.height / 10 / (state.tiers === 1 ? 1 : 1.25);
const topY = () => tierHeight() * state.tiers;

function inside(x, z) {
  const points = rim(outline(topRadius() * 0.9), 80);
  let hit = false;
  for (let i = 0, j = points.length - 1; i < points.length; j = i++) {
    const a = points[i], b = points[j];
    if (a.y > z !== b.y > z && x < ((b.x - a.x) * (z - a.y)) / (b.y - a.y) + a.x) hit = !hit;
  }
  return hit;
}

/* ---------- свечи и украшения ---------- */

function extruded(points, depth, material) {
  const shape = new THREE.Shape(points.map(([x, y]) => new THREE.Vector2(x, y)));
  const geometry = new THREE.ExtrudeGeometry(shape, { depth, bevelThickness: 0.01, bevelSize: 0.01, bevelSegments: 2 });
  geometry.translate(0, 0, -depth / 2);
  return mesh(geometry, material);
}
const starPoints = (r) => Array.from({ length: 10 }, (_, i) => {
  const a = (i / 10) * Math.PI * 2 + Math.PI / 2;
  return [Math.cos(a) * r * (i % 2 ? 0.45 : 1), Math.sin(a) * r * (i % 2 ? 0.45 : 1)];
});
const heartPoints = (r) => Array.from({ length: 40 }, (_, i) => {
  const t = (i / 40) * Math.PI * 2;
  return [(16 * Math.sin(t) ** 3 * r) / 16, ((13 * Math.cos(t) - 5 * Math.cos(2 * t) - 2 * Math.cos(3 * t) - Math.cos(4 * t)) * r) / 16];
});
// семь сегментов цифры: [x, y, лежит ли]
const SEGMENTS = ["abcdef", "bc", "abged", "abgcd", "fgbc", "afgcd", "afgedc", "abc", "abcdefg", "abcdfg"];
const BARS = {
  a: [0, 0.36, 1], b: [0.09, 0.27, 0], c: [0.09, 0.09, 0], d: [0, 0, 1],
  e: [-0.09, 0.09, 0], f: [-0.09, 0.27, 0], g: [0, 0.18, 1],
};

function flame(y) {
  const light = new THREE.Mesh(new THREE.SphereGeometry(0.035, 12, 12), new THREE.MeshBasicMaterial({ color: "#ffb52e" }));
  light.scale.y = 1.9;
  light.position.y = y + 0.08;
  return light;
}

function candle(item) {
  const group = new THREE.Group();
  const h = item.height / 10;
  const color = item.type === "silver" ? "#d8dce2" : item.color;
  const material = item.type === "gold" ? gold() : mat(color, { metalness: item.type === "silver" ? 1 : 0, roughness: 0.3 });
  if (item.type === "digit") {
    group.add(cylinder(0.015, 0.2, mat("#fff"), 0, 0.1, 0));
    for (const name of SEGMENTS[item.digit]) {
      const [x, y, flat] = BARS[name];
      const bar = mesh(new THREE.CapsuleGeometry(0.035, 0.13, 4, 8), material, x, 0.22 + y);
      if (flat) bar.rotation.z = Math.PI / 2;
      group.add(bar);
    }
    group.add(flame(0.62));
    return group;
  }
  group.add(cylinder(item.type === "plain" ? 0.032 : 0.038, h, material, 0, h / 2, 0));
  if (item.type === "plain" || item.type === "color") {
    // белые витки, чтобы свеча была похожа на настоящую
    for (let y = 0.07; y < h - 0.03; y += 0.1) {
      const ring = mesh(new THREE.TorusGeometry(0.036, 0.008, 6, 20), mat("#fff"), 0, y);
      ring.rotation.x = Math.PI / 2 + 0.35;
      group.add(ring);
    }
  }
  let top = h;
  if (item.type === "star" || item.type === "heart") {
    const topper = extruded((item.type === "star" ? starPoints : heartPoints)(0.12), 0.05, material);
    topper.position.y = h + 0.1;
    group.add(topper);
    top = h + 0.2;
  }
  group.add(flame(top));
  return group;
}

const group3 = (...children) => {
  const group = new THREE.Group();
  if (children.length) group.add(...children);
  return group;
};
const MAKERS = {
  strawberry() {
    const profile = [[0, 0], [0.07, 0.04], [0.13, 0.15], [0.12, 0.23], [0.06, 0.27], [0, 0.275]];
    const group = group3(mesh(new THREE.LatheGeometry(profile.map(([x, y]) => new THREE.Vector2(x, y)), 24), shiny("#c8102e", { roughness: 0.35 })));
    for (let i = 0; i < 6; i++) {
      const a = (i / 6) * Math.PI * 2;
      const leaf = mesh(new THREE.ConeGeometry(0.03, 0.11, 4), mat("#3d7a2a"), Math.cos(a) * 0.05, 0.275, Math.sin(a) * 0.05);
      leaf.rotation.set(0, -a, Math.PI / 2, "YXZ");
      group.add(leaf);
    }
    return group;
  },
  raspberry() {
    const group = group3();
    const material = shiny("#c2185b", { roughness: 0.3 });
    [[0.07, 7], [0.095, 9], [0.08, 8], [0.045, 5]].forEach(([r, n], ring) => {
      for (let i = 0; i < n; i++) group.add(sphere(0.035, material, Math.cos((i / n) * 6.28) * r, 0.035 + ring * 0.045, Math.sin((i / n) * 6.28) * r));
    });
    return group;
  },
  blueberry() {
    const crown = mesh(new THREE.TorusGeometry(0.025, 0.008, 6, 12), mat("#1d2440"), 0, 0.172);
    crown.rotation.x = Math.PI / 2;
    return group3(sphere(0.09, mat("#33406e", { roughness: 0.45 }), 0, 0.085, 0), crown);
  },
  cherry() {
    const curve = new THREE.QuadraticBezierCurve3(new THREE.Vector3(0, 0.2, 0), new THREE.Vector3(0.01, 0.36, 0), new THREE.Vector3(0.13, 0.42, 0));
    return group3(sphere(0.11, shiny("#8e0b1f"), 0, 0.1, 0), mesh(new THREE.TubeGeometry(curve, 12, 0.01, 6), mat("#5c7a2a")));
  },
  kiwi() {
    const group = group3(
      cylinder(0.15, 0.06, mat("#7a5c2e"), 0, 0.03, 0),
      cylinder(0.138, 0.062, shiny("#8cbf3f"), 0, 0.031, 0),
      cylinder(0.045, 0.064, mat("#f3f0d0"), 0, 0.032, 0),
    );
    for (let i = 0; i < 14; i++) group.add(sphere(0.008, mat("#1a1a10"), Math.cos(i * 0.449) * 0.075, 0.063, Math.sin(i * 0.449) * 0.075));
    return group;
  },
  banana: () => group3(
    cylinder(0.12, 0.06, shiny("#f6e3a1", { roughness: 0.4 }), 0, 0.03, 0),
    cylinder(0.04, 0.062, mat("#e8cd7a"), 0, 0.031, 0),
  ),
  ball: () => group3(sphere(0.1, shiny("#4a2415"), 0, 0.095, 0)),
  curl() {
    const group = group3();
    for (let i = 0; i < 3; i++) {
      const curl = mesh(new THREE.TorusGeometry(0.07, 0.022, 8, 24, Math.PI * 1.6), mat("#5a3321"), (i - 1) * 0.045, 0.075 + (i % 2) * 0.03);
      curl.rotation.set(0.3 * i, i * 0.9, i);
      group.add(curl);
    }
    return group;
  },
  choco_heart() {
    const piece = extruded(heartPoints(0.14), 0.05, shiny("#4a2415"));
    piece.position.y = 0.13;
    return group3(piece);
  },
  shard() {
    const piece = extruded([[-0.14, 0], [0.13, 0], [0.08, 0.34], [-0.04, 0.26]], 0.03, shiny("#3b1c10"));
    piece.rotation.x = -0.18;
    return group3(piece);
  },
  flower() {
    const group = group3(sphere(0.045, mat("#ffd23f"), 0, 0.06, 0));
    for (let i = 0; i < 6; i++) {
      const a = (i / 6) * Math.PI * 2;
      const petal = sphere(0.08, mat("#f7a1c4"), Math.cos(a) * 0.09, 0.035, Math.sin(a) * 0.09);
      petal.scale.set(1, 0.35, 0.7);
      petal.rotation.y = -a;
      group.add(petal);
    }
    return group;
  },
  pearls() {
    const group = group3();
    const material = shiny("#fdf6ea", { metalness: 0.3 });
    for (let i = 0; i < 7; i++) group.add(sphere(0.038, material, i ? Math.cos(i * 1.047) * 0.09 : 0, 0.036, i ? Math.sin(i * 1.047) * 0.09 : 0));
    return group;
  },
  sprinkles() {
    const group = group3();
    const colors = ["#e63946", "#ffb703", "#2a9d8f", "#4895ef", "#f72585"];
    for (let i = 0; i < 40; i++) {
      const r = Math.sqrt((i + 0.5) / 40) * 0.24;
      const piece = mesh(new THREE.CapsuleGeometry(0.01, 0.05, 3, 6), mat(colors[i % 5]), Math.cos(i * 2.4) * r, 0.012, Math.sin(i * 2.4) * r);
      piece.rotation.set(Math.PI / 2, 0, i * 1.7);
      group.add(piece);
    }
    return group;
  },
  macaron() {
    const halves = [0.045, 0.14].map((y) => {
      const half = sphere(0.14, mat("#f4a7b9", { roughness: 0.7 }), 0, y, 0);
      half.scale.y = 0.38;
      return half;
    });
    return group3(...halves, cylinder(0.125, 0.05, mat("#fff1d6"), 0, 0.092, 0));
  },
  rosette: () => group3(...[[0.1, 0.05, 0.035], [0.065, 0.045, 0.08], [0.032, 0.035, 0.12]].map(([r, tube, y]) => {
    const ring = mesh(new THREE.TorusGeometry(r, tube, 10, 24), mat("#fff3df"), 0, y);
    ring.rotation.x = Math.PI / 2;
    return ring;
  })),
  leaf() {
    const piece = extruded([[0, -0.15], [0.08, -0.04], [0.06, 0.08], [0, 0.16], [-0.05, 0.05], [-0.08, -0.05]], 0.008, gold());
    piece.rotation.x = -Math.PI / 2 + 0.15;
    piece.position.y = 0.03;
    return group3(piece);
  },
  topper() {
    const canvas = textCanvas({ ...DEFAULT.text, value: "Tabriklaymiz!", color: "#d9ad55", size: 100, outline: "#7a5a1a" }, 512, 160);
    const sign = new THREE.Mesh(new THREE.PlaneGeometry(0.8, 0.25), new THREE.MeshStandardMaterial({ map: texture(canvas), transparent: true, alphaTest: 0.3, side: THREE.DoubleSide, metalness: 0.4, roughness: 0.4 }));
    sign.position.y = 0.52;
    return group3(cylinder(0.012, 0.45, gold(), -0.18, 0.22, 0), cylinder(0.012, 0.45, gold(), 0.18, 0.22, 0), sign);
  },
};

/* ---------- надпись ---------- */

function texture(canvas) {
  const map = new THREE.CanvasTexture(canvas);
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 8;
  return map;
}

// curve: радиус дуги в пикселях, 0 — прямая строка
function textCanvas(text, width, height, curve = 0) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const g = canvas.getContext("2d");
  let size = text.size * (width / 700);
  const font = () => `${text.bold ? 700 : 400} ${size}px "${text.font}", cursive`;
  const spacing = text.spacing * (width / 700);
  g.font = font();
  g.letterSpacing = `${spacing}px`;
  const room = curve ? curve * 2.6 : width * 0.94;
  const wide = g.measureText(text.value).width;
  if (wide > room) size *= room / wide; // длинная надпись уменьшается, а не обрезается
  g.font = font();
  g.textBaseline = "middle";
  g.fillStyle = text.color;
  g.strokeStyle = text.outline || "transparent";
  g.lineWidth = size / 10;
  g.lineJoin = "round";
  const draw = (value, x) => {
    if (text.outline) g.strokeText(value, x, 0);
    g.fillText(value, x, 0);
  };
  const slant = -text.slant / 60;
  if (curve) {
    g.letterSpacing = "0px";
    g.textAlign = "center";
    const letters = [...text.value];
    const widths = letters.map((letter) => g.measureText(letter).width + spacing);
    let angle = -widths.reduce((a, b) => a + b, 0) / curve / 2;
    letters.forEach((letter, i) => {
      angle += widths[i] / curve / 2;
      g.save();
      g.translate(width / 2 + Math.sin(angle) * curve, height / 2 + curve * 0.55 - Math.cos(angle) * curve);
      g.rotate(angle);
      g.transform(1, 0, slant, 1, 0, 0);
      draw(letter, 0);
      g.restore();
      angle += widths[i] / curve / 2;
    });
  } else {
    const x = { left: width * 0.03, center: width / 2, right: width * 0.97 }[text.align];
    g.textAlign = text.align;
    g.translate(0, height / 2);
    g.transform(1, 0, slant, 1, 0, 0);
    draw(text.value, x);
  }
  return canvas;
}

function decal(canvas, width, height) {
  const object = new THREE.Mesh(
    new THREE.PlaneGeometry(width, height),
    new THREE.MeshStandardMaterial({ map: texture(canvas), transparent: true, roughness: 0.4, depthWrite: false }),
  );
  object.rotation.x = -Math.PI / 2;
  return object;
}

// надпись на боку: лента повторяет контур нижнего яруса, поэтому подходит любой форме
function sideText(text) {
  // рельефные покрытия выступают наружу: надпись должна быть перед ними
  const shape = outline(radius() + (state.coating === "ruffled" ? 0.085 : state.coating === "drip" ? 0.045 : 0.012));
  const length = shape.getLength();
  const points = rim(shape, 400);
  const score = (p) => p.y - Math.abs(p.x) * 0.5; // самая передняя и средняя точка
  let front = 0;
  points.forEach((p, i) => { if (score(p) > score(points[front])) front = i; });
  const span = Math.min(radius() * 2.2, length * 0.4);
  const segments = Math.round((span / length) * 400);
  const height = tierHeight() * 0.6;
  const bottom = tierHeight() * 0.22;
  // обход контура может идти в любую сторону: лента всегда слева направо для зрителя
  const forward = points[(front + 5) % 400].x > points[(front + 395) % 400].x ? 1 : -1;
  const positions = [], uvs = [], index = [];
  for (let i = 0; i <= segments; i++) {
    const p = points[(front + forward * (i - Math.floor(segments / 2)) + 800) % 400];
    positions.push(p.x, bottom, p.y, p.x, bottom + height, p.y);
    uvs.push(i / segments, 0, i / segments, 1);
    if (i < segments) index.push(i * 2, i * 2 + 2, i * 2 + 1, i * 2 + 1, i * 2 + 2, i * 2 + 3);
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setIndex(index);
  geometry.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
  geometry.computeVertexNormals();
  const canvas = textCanvas(text, 1024, Math.round((1024 * height) / span));
  return new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ map: texture(canvas), transparent: true, side: THREE.DoubleSide, roughness: 0.4 }));
}

function lettering() {
  const text = state.text;
  if (!text.value.trim()) return null;
  if (text.pos === "side") return sideText(text);
  const r = topRadius();
  const y = topY() + (state.coating === "drip" ? 0.035 : 0.008);
  if (text.pos === "plaque") {
    const face = decal(textCanvas(text, 1024, 440), r * 1.32, r * 0.57);
    face.position.set(0, y + 0.062, r * 0.12);
    return group3(mesh(new THREE.BoxGeometry(r * 1.4, 0.06, r * 0.6), shiny(text.plaque), 0, y + 0.03, r * 0.12), face);
  }
  const width = r * { diagonal: 1.8, edge: 1.3, curved: 1.7, center: 1.6 }[text.pos];
  const height = text.pos === "curved" ? width : width * 0.4;
  const object = decal(textCanvas(text, 1024, Math.round((1024 * height) / width), text.pos === "curved" ? 380 : 0), width, height);
  object.position.set(0, y, text.pos === "edge" ? r * 0.55 : 0);
  if (text.pos === "diagonal") object.rotation.z = Math.PI / 5;
  return object;
}

/* ---------- сборка сцены ---------- */

const cake = new THREE.Group();
scene.add(cake);
const highlight = new THREE.BoxHelper(cake, "#d9ad55");
highlight.visible = false;
scene.add(highlight);
let movable = [];

function dispose(object) {
  object.traverse((child) => {
    child.geometry?.dispose();
    child.material?.map?.dispose(); // общие текстуры рельефа лежат в bumpMap и переживают пересборку
    child.material?.dispose();
    if (child.isInstancedMesh) child.dispose();
  });
}

function build() {
  dispose(cake);
  cake.clear();
  movable = [];
  const height = tierHeight();
  TIERS[state.tiers].forEach((factor, i) => {
    const shape = outline(radius() * factor);
    const body = slab(shape, height, coatingMaterial());
    body.position.y = height * i;
    cake.add(body);
    tierDetails(cake, shape, height * i, height);
  });
  const r = topRadius();
  for (const list of ["items", "candles"]) {
    state[list].forEach((item, index) => {
      const object = list === "items" ? MAKERS[item.type]() : candle(item);
      object.position.set(item.x * r, topY(), item.z * r);
      if (list === "items") {
        object.rotation.y = item.rot;
        object.scale.setScalar(item.scale);
      }
      object.userData = { list, index };
      cake.add(object);
      movable.push(object);
    });
  }
  const text = lettering();
  if (text) cake.add(text);
  showSelection();
}

function showSelection() {
  const object = selected && movable.find((o) => o.userData.list === selected.list && o.userData.index === selected.index);
  if (!object) selected = null;
  highlight.visible = Boolean(object);
  if (object) highlight.setFromObject(object);
  const box = document.getElementById("selected");
  box.hidden = !object;
  // свечу можно только скопировать или удалить
  for (const button of box.querySelectorAll("button")) {
    button.hidden = selected?.list === "candles" && !["copy", "delete"].includes(button.dataset.act);
  }
}

/* ---------- история ---------- */

function store(value) {
  try { localStorage.setItem(KEY, value); } catch {}
}

function remember() {
  const now = JSON.stringify(state);
  if (now === history[step]) return;
  history = [...history.slice(Math.max(0, step - 60), step + 1), now];
  step = history.length - 1;
  store(now);
  buttons();
}

function travel(to) {
  if (to < 0 || to >= history.length) return;
  step = to;
  state = JSON.parse(history[step]);
  store(history[step]);
  selected = null;
  refresh();
}

function buttons() {
  document.getElementById("undo").disabled = step === 0;
  document.getElementById("redo").disabled = step === history.length - 1;
}

function refresh({ panel = true } = {}) {
  build();
  if (panel) options();
  summary();
  buttons();
}

function change(values) {
  Object.assign(state, values);
  refresh();
  remember();
}

/* ---------- добавление ---------- */

// первое свободное место по спирали от центра
function place(taken) {
  // полоса под надписью сверху не занимается
  const written = state.text.value && state.text.pos !== "side";
  const line = state.text.pos === "edge" ? 0.55 : 0.1;
  for (let i = 0; i < 90; i++) {
    const r = Math.sqrt(i / 90) * 0.75;
    const x = Math.cos(i * 2.4) * r, z = Math.sin(i * 2.4) * r;
    if ((!written || Math.abs(z - line) > 0.42) && taken.every((p) => Math.hypot(p.x - x, p.z - z) > 0.22) && inside(x * topRadius(), z * topRadius())) return { x, z };
  }
  return { x: (Math.random() - 0.5) * 0.6, z: (Math.random() - 0.5) * 0.6 };
}

function addCandles() {
  for (let i = 0; i < draft.count && state.candles.length < MAX_CANDLES; i++) {
    const { count, ...kind } = draft;
    state.candles.push({ ...kind, ...place([...state.candles, ...state.items]) });
  }
  refresh();
  remember();
}

function addItem(type) {
  if (state.items.length >= MAX_ITEMS) return;
  state.items.push({ type, rot: 0, scale: 1, ...place([...state.items, ...state.candles]) });
  selected = { list: "items", index: state.items.length - 1 };
  refresh();
  remember();
}

/* ---------- панель настроек ---------- */

const el = (tag, props = {}, ...children) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
};
const group = (title, ...children) => el("fieldset", {}, el("legend", { textContent: title }), ...children);
function choices(values, current, pick, extra) {
  return el("div", { className: "cake-choices" }, ...Object.entries(values).map(([key, label]) => {
    const button = el("button", { type: "button", textContent: label, onclick: () => pick(key) });
    button.setAttribute("aria-pressed", String(key) === String(current));
    extra?.(button, key);
    return button;
  }));
}
// custom = false: свой цвет для этого поля не изготавливают
const swatches = (current, pick, custom = true) => el("div", { className: "cake-choices" },
  ...Object.entries(COLORS).map(([value, label]) => {
    const button = el("button", { type: "button", className: "cake-swatch", title: label, onclick: () => pick(value) });
    button.style.background = value;
    button.setAttribute("aria-label", label);
    button.setAttribute("aria-pressed", value === current);
    return button;
  }),
  ...(custom ? [el("input", { type: "color", value: current, title: "O‘z rangingiz", ariaLabel: "O‘z rangingiz", onchange: (e) => pick(e.target.value) })] : []),
);
// пока ползунок тянут, меняется только сцена; в историю попадает отпущенное значение
function slider(title, value, min, max, set) {
  const input = el("input", { type: "range", min, max, value });
  input.oninput = () => { set(Number(input.value)); refresh({ panel: false }); };
  input.onchange = () => remember();
  return el("label", { className: "field" }, title, input);
}
const setText = (values) => change({ text: { ...state.text, ...values } });
const pickDraft = (values) => { Object.assign(draft, values); options(); };

const PANELS = {
  shape: () => [
    ...(catalog.templates.length
      ? [group("Tayyor namunalar", choices(Object.fromEntries(catalog.templates.map((t, i) => [i, t.name])), null,
        (i) => { selected = null; change(fit(complete(copy(catalog.templates[i].data)))); }))]
      : []),
    group("Shakli", choices(SHAPES, state.shape, (shape) => change({ shape }))),
    group("Diametri", choices(SIZES, state.size, (size) => change({ size: Number(size) }))),
    group("Qavatlar", choices(TIER_NAMES, state.tiers, (tiers) => change({ tiers: Number(tiers) }))),
    slider("Balandligi", state.height, 7, 15, (height) => { state.height = height; }),
  ],
  color: () => [
    group("Rangi", swatches(state.color, (color) => change({ color }), Boolean(CUSTOM_COLOR))),
    group("Qoplama", choices(COATINGS, state.coating, (coating) => change({ coating }))),
    ...(["glaze", "drip"].includes(state.coating) ? [group("Glazur rangi", swatches(state.glaze, (glaze) => change({ glaze }), Boolean(CUSTOM_COLOR)))] : []),
  ],
  candle: () => [
    group("Turi", choices(CANDLES, draft.type, (type) => pickDraft({ type }))),
    ...(draft.type === "digit"
      ? [group("Raqam", choices(Object.fromEntries([..."0123456789"].map((d) => [d, d])), draft.digit, (digit) => pickDraft({ digit })))]
      : []),
    ...(["gold", "silver"].includes(draft.type) ? [] : [group("Rangi", swatches(draft.color, (color) => pickDraft({ color })))]),
    el("label", { className: "field" }, "Balandligi", el("input", { type: "range", min: 3, max: 9, value: draft.height, onchange: (e) => { draft.height = Number(e.target.value); } })),
    el("label", { className: "field" }, "Soni", el("input", { type: "number", min: 1, max: MAX_CANDLES, value: draft.count, onchange: (e) => { draft.count = Math.min(Math.max(Math.round(e.target.value) || 1, 1), MAX_CANDLES); e.target.value = draft.count; } })),
    el("button", { type: "button", className: "btn", textContent: "Sham qo‘shish", disabled: !draft.type || state.candles.length >= MAX_CANDLES, onclick: addCandles }),
    el("button", { type: "button", className: "btn-quiet", textContent: "Shamlarni olib tashlash", disabled: !state.candles.length, onclick: () => change({ candles: [] }) }),
  ],
  item: () => [
    el("p", { className: "text-sm text-muted", textContent: "Qo‘shing, so‘ng tort ustida sudrab joylang." }),
    ...Object.entries(ITEM_GROUPS).flatMap(([title, keys]) => {
      const values = Object.fromEntries(keys.filter((key) => key in ITEM_NAMES).map((key) => [key, ITEM_NAMES[key]]));
      return Object.keys(values).length ? [group(title, choices(values, null, addItem))] : [];
    }),
  ],
  text: () => {
    const text = state.text;
    const input = el("input", { value: text.value, maxLength: 40, placeholder: "Tug‘ilgan kuning bilan!" });
    input.oninput = () => { state.text.value = input.value; refresh({ panel: false }); };
    input.onchange = () => remember();
    const check = (label, value, set) => el("label", { className: "choice" }, el("input", { type: "checkbox", checked: value, onchange: (e) => set(e.target.checked) }), label);
    return [
      el("label", { className: "field" }, "Yozuv matni", input),
      group("Joyi", choices(POSITIONS, text.pos, (pos) => setText({ pos }))),
      group("Shrift", choices(FONTS, text.font, (font) => setText({ font }), (button, font) => { button.style.fontFamily = `"${font}"`; })),
      group("Matn rangi", swatches(text.color, (color) => setText({ color }))),
      slider("O‘lchami", text.size, 40, 160, (size) => { state.text.size = size; }),
      slider("Qiyaligi", text.slant, -20, 20, (slant) => { state.text.slant = slant; }),
      slider("Harflar orasi", text.spacing, 0, 20, (spacing) => { state.text.spacing = spacing; }),
      group("Tekislash", choices({ left: "Chap", center: "Markaz", right: "O‘ng" }, text.align, (align) => setText({ align }))),
      check("Qalin", text.bold, (bold) => setText({ bold })),
      check("Hoshiya", Boolean(text.outline), (on) => setText({ outline: on ? "#ffffff" : "" })),
      ...(text.pos === "plaque" ? [group("Taxtacha rangi", swatches(text.plaque, (plaque) => setText({ plaque })))] : []),
    ];
  },
};

function options() {
  const box = document.getElementById("options");
  const scroll = box.scrollTop;
  box.replaceChildren(...PANELS[tab]());
  box.scrollTop = scroll;
}

function summary() {
  const count = (list, names) => Object.entries(list.reduce((all, item) => ({ ...all, [item.type]: (all[item.type] || 0) + 1 }), {}))
    .map(([type, n]) => `${names[type]} × ${n}`).join(", ") || "yo‘q";
  const written = state.text.value.trim();
  const rows = [
    ["Shakl", `${SHAPES[state.shape]}, ${state.size} sm, ${state.tiers} qavat`],
    ["Balandligi", `${state.height} sm`],
    ["Rang", COLORS[state.color] || state.color],
    ["Qoplama", COATINGS[state.coating]],
    ["Shamlar", count(state.candles, CANDLES)],
    ["Bezaklar", count(state.items, ITEM_NAMES)],
    ["Yozuv", written ? `«${written}» (${POSITIONS[state.text.pos]})` : "yo‘q"],
  ];
  document.getElementById("summary").replaceChildren(...rows.map(([name, value]) =>
    el("div", {}, el("dt", { textContent: name }), el("dd", { textContent: value }))));
  reprice();
}

/* ---------- цена и корзина ---------- */

const body = (extra = {}) => new URLSearchParams({
  product_id: editor.dataset.product, design: JSON.stringify(state), ...extra,
});
const buyButtons = [...document.querySelectorAll(".js-buy")];
let pricing = 0;
let latest = 0;

function show(error, total = "—", rows = []) {
  for (const node of document.querySelectorAll(".js-error")) {
    node.textContent = error;
    node.hidden = !error;
  }
  for (const node of document.querySelectorAll(".js-total")) node.textContent = total;
  document.getElementById("price").replaceChildren(...rows.map(([name, amount]) =>
    el("li", {}, el("span", { textContent: name }), el("span", { textContent: amount }))));
  for (const button of buyButtons) button.disabled = Boolean(error);
}

// цену считает сервер: в браузере ей нельзя доверять и незачем дублировать расчёт
function reprice() {
  clearTimeout(pricing);
  for (const button of buyButtons) button.disabled = true;
  pricing = setTimeout(async () => {
    const request = ++latest;
    try {
      const response = await fetch("/cake/quote", { method: "POST", body: body() });
      const data = await response.json();
      if (request === latest) show(data.error ?? "", data.total, data.rows);
    } catch {
      if (request === latest) show("Narxni hisoblab bo‘lmadi. Internetni tekshiring.");
    }
  }, 300);
}

// картинка для корзины: прозрачный фон сцены в JPEG стал бы чёрным
function snapshot() {
  view("preview");
  highlight.visible = false;
  renderer.render(scene, camera);
  const source = renderer.domElement;
  const scale = Math.min(1, 900 / Math.max(source.width, source.height));
  const canvas = el("canvas", { width: source.width * scale, height: source.height * scale });
  const g = canvas.getContext("2d");
  g.fillStyle = "#f7eee2";
  g.fillRect(0, 0, canvas.width, canvas.height);
  g.drawImage(source, 0, 0, canvas.width, canvas.height);
  showSelection();
  return new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.85));
}

async function buy() {
  for (const button of buyButtons) button.disabled = true;
  try {
    const form = new FormData();
    for (const [name, value] of body({ line: catalog.line })) form.set(name, value);
    const preview = await snapshot();
    if (preview) form.set("preview", preview, "tort.jpg");
    const response = await fetch("/cart/cake", { method: "POST", body: form });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    location.href = "/cart";
  } catch (error) {
    show(error.message || "Savatga qo‘shib bo‘lmadi. Qayta urinib ko‘ring.");
    for (const button of buyButtons) button.disabled = false;
  }
}
for (const button of buyButtons) button.onclick = buy;

/* ---------- камера ---------- */

function view(name) {
  const spin = document.querySelector('[data-view="spin"]');
  controls.autoRotate = name === "spin" && !controls.autoRotate;
  spin.setAttribute("aria-pressed", controls.autoRotate);
  if (name === "spin") return;
  // свечи и топпер тоже должны попасть в кадр
  const extra = Math.max(0.3, ...state.candles.map((c) => c.height / 10 + 0.4), ...state.items.map((i) => (i.type === "topper" ? 0.7 * i.scale : 0)));
  const height = topY() + extra;
  // на узком экране камера отходит дальше, чтобы торт помещался по ширине
  const far = (Math.max(radius() * 2, height) * 2.1 + 1.6) / Math.min(1, camera.aspect * 1.1);
  controls.target.set(0, height / 2, 0);
  const direction = { preview: [0, 0.55, 1], top: [0, 1, 0.001], side: [1, 0.12, 0] }[name];
  camera.position.copy(new THREE.Vector3(...direction).normalize().multiplyScalar(far)).add(controls.target);
  controls.update();
}

/* ---------- мышь и палец ---------- */

const ray = new THREE.Raycaster();
const pointer = new THREE.Vector2();
let drag = null;

function aim(event) {
  const box = renderer.domElement.getBoundingClientRect();
  pointer.set(((event.clientX - box.left) / box.width) * 2 - 1, -((event.clientY - box.top) / box.height) * 2 + 1);
  ray.setFromCamera(pointer, camera);
}

// capture: объект перехватывает жест раньше, чем камера начнёт вращаться
renderer.domElement.addEventListener("pointerdown", (event) => {
  aim(event);
  const [hit] = ray.intersectObjects(movable, true);
  let object = hit?.object;
  while (object && !object.userData.list) object = object.parent;
  selected = object ? { ...object.userData } : null;
  showSelection();
  if (!object) return;
  controls.enabled = false;
  drag = { object, id: event.pointerId };
  renderer.domElement.setPointerCapture(event.pointerId);
}, { capture: true });

renderer.domElement.addEventListener("pointermove", (event) => {
  if (!drag || event.pointerId !== drag.id) return;
  aim(event);
  const point = ray.ray.intersectPlane(new THREE.Plane(new THREE.Vector3(0, 1, 0), -topY()), new THREE.Vector3());
  if (!point || !inside(point.x, point.z)) return;
  const { list, index } = drag.object.userData;
  state[list][index].x = point.x / topRadius();
  state[list][index].z = point.z / topRadius();
  drag.object.position.set(point.x, topY(), point.z);
  highlight.setFromObject(drag.object);
});

for (const name of ["pointerup", "pointercancel"]) {
  renderer.domElement.addEventListener(name, () => {
    if (!drag) return;
    drag = null;
    controls.enabled = true;
    remember();
  });
}

/* ---------- кнопки ---------- */

for (const button of document.querySelectorAll("[data-tab]")) {
  button.onclick = () => {
    // на телефоне повторное нажатие сворачивает панель, чтобы торт был виден целиком
    editor.classList.toggle("sheet-closed", tab === button.dataset.tab && !editor.classList.contains("sheet-closed"));
    tab = button.dataset.tab;
    for (const other of document.querySelectorAll("[data-tab]")) other.setAttribute("aria-selected", other === button);
    document.getElementById("options").scrollTop = 0;
    options();
  };
}
for (const button of document.querySelectorAll("[data-view]")) button.onclick = () => view(button.dataset.view);
document.getElementById("undo").onclick = () => travel(step - 1);
document.getElementById("redo").onclick = () => travel(step + 1);
document.getElementById("reset").onclick = () => {
  selected = null;
  change(copy(DEFAULT));
};
document.getElementById("full").hidden = !stage.requestFullscreen;
document.getElementById("full").onclick = () => (document.fullscreenElement ? document.exitFullscreen() : stage.requestFullscreen());
for (const button of document.querySelectorAll("[data-act]")) {
  button.onclick = () => {
    if (!selected) return;
    const { list, index } = selected;
    const item = state[list][index];
    const act = button.dataset.act;
    if (act === "turn") item.rot += Math.PI / 8;
    if (act === "bigger") item.scale = Math.min(item.scale * 1.15, 2);
    if (act === "smaller") item.scale = Math.max(item.scale / 1.15, 0.5);
    if (act === "copy" && state[list].length < (list === "items" ? MAX_ITEMS : MAX_CANDLES)) {
      state[list].push({ ...item, ...place([...state.items, ...state.candles]) });
      selected = { list, index: state[list].length - 1 };
    }
    if (act === "delete") {
      state[list].splice(index, 1);
      selected = null;
    }
    refresh();
    remember();
  };
}
document.getElementById("shot").onclick = () => {
  highlight.visible = false;
  renderer.render(scene, camera); // снимок берётся сразу после кадра, пока буфер не очищен
  el("a", { href: renderer.domElement.toDataURL("image/png"), download: "mehribon-tort.png" }).click();
  showSelection();
};

function resize() {
  const { clientWidth: width, clientHeight: height } = stage;
  renderer.setSize(width, height, false);
  camera.aspect = width / height;
  camera.updateProjectionMatrix();
}
new ResizeObserver(resize).observe(stage);

resize();
refresh();
view("preview");
renderer.setAnimationLoop(() => {
  controls.update();
  renderer.render(scene, camera);
});
// шрифты приходят позже сцены: надпись перерисовывается, когда они загрузятся
Promise.allSettled(Object.keys(FONTS).map((font) => document.fonts.load(`40px "${font}"`))).then(() => refresh());
