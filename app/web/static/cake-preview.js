// «Торт дня» на главной: маленький 3D-торт медленно вращается.
// Three.js грузится, только когда блок показался; вне экрана анимация стоит.
// Без WebGL или сети остаётся фото, которое уже лежит в блоке.
const box = document.querySelector("[data-cake-preview]");

async function start() {
  const THREE = await import("https://unpkg.com/three@0.170.0/build/three.module.min.js");
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 50);
  camera.position.set(0, 3, 7);
  camera.lookAt(0, 0.7, 0);
  scene.add(new THREE.HemisphereLight(0xfff6e8, 0x450817, 1.7));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6);
  sun.position.set(3, 6, 4);
  scene.add(sun);

  const cream = new THREE.MeshStandardMaterial({ color: 0xf7eee2, roughness: 0.6 });
  const berry = new THREE.MeshStandardMaterial({ color: 0x9b1030, roughness: 0.35 });
  const gold = new THREE.MeshStandardMaterial({ color: 0xd9ad55, metalness: 0.7, roughness: 0.35 });
  const cake = new THREE.Group();
  cake.add(new THREE.Mesh(new THREE.CylinderGeometry(2.1, 2.1, 0.08, 64), gold));
  // два яруса, по низу каждого жемчужины, наверху ягоды по кругу
  let bottom = 0.04;
  for (const [radius, height] of [[1.55, 0.95], [1.05, 0.8]]) {
    const tier = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, height, 64), cream);
    tier.position.y = bottom + height / 2;
    cake.add(tier);
    const pearl = new THREE.SphereGeometry(0.06, 12, 8);
    for (let i = 0; i < 36; i += 1) {
      const angle = (i / 36) * Math.PI * 2;
      const bead = new THREE.Mesh(pearl, gold);
      bead.position.set(Math.cos(angle) * radius, bottom + 0.06, Math.sin(angle) * radius);
      cake.add(bead);
    }
    bottom += height;
  }
  const dot = new THREE.SphereGeometry(0.13, 16, 12);
  for (let i = 0; i < 9; i += 1) {
    const angle = (i / 9) * Math.PI * 2;
    const item = new THREE.Mesh(dot, berry);
    item.position.set(Math.cos(angle) * 0.75, bottom + 0.1, Math.sin(angle) * 0.75);
    cake.add(item);
  }
  scene.add(cake);

  box.append(renderer.domElement);
  const resize = () => {
    renderer.setSize(box.clientWidth, box.clientHeight, false);
    camera.aspect = box.clientWidth / box.clientHeight;
    camera.updateProjectionMatrix();
    renderer.render(scene, camera);
  };
  resize();
  new ResizeObserver(resize).observe(box);
  box.classList.add("ready");
  if (calm) return;

  let visible = true;
  let running = false;
  const play = () => {
    if (running) return;
    running = true;
    let last = performance.now();
    const tick = (now) => {
      if (!visible) {
        running = false;
        return;
      }
      cake.rotation.y += (now - last) * 0.00035;
      last = now;
      renderer.render(scene, camera);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  };
  new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    if (visible) play();
  }).observe(box);
}

if (box) {
  const watcher = new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting) return;
    watcher.disconnect();
    start().catch(() => {}); // фото остаётся
  }, { rootMargin: "200px" });
  watcher.observe(box);
}
