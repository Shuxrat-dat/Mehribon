// Кабинет курьера: сверка заказов раз в 10 секунд и звуковой сигнал о новом заказе.
(() => {
  const live = document.getElementById("live");
  const toggle = document.getElementById("sound-toggle");
  if (!live || !toggle) return;

  let context = null;
  let enabled = false;
  try { enabled = localStorage.getItem("courier-sound") === "1"; } catch {}

  const paint = () => {
    toggle.textContent = enabled ? "🔔 Ovozli signal yoqilgan" : "🔕 Ovozli signalni yoqish";
    toggle.setAttribute("aria-pressed", String(enabled));
  };

  const unlock = () => {
    context ??= new (window.AudioContext || window.webkitAudioContext)();
    if (context.state === "suspended") context.resume();
  };

  // три коротких сигнала; браузер разрешает звук только после нажатия пользователя
  const beep = () => {
    if (!enabled || !context) return;
    for (let i = 0; i < 3; i++) {
      const start = context.currentTime + i * 0.35;
      const osc = context.createOscillator();
      const gain = context.createGain();
      osc.type = "sine";
      osc.frequency.value = i === 2 ? 1175 : 880;
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(0.4, start + 0.03);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.28);
      osc.connect(gain).connect(context.destination);
      osc.start(start);
      osc.stop(start + 0.3);
    }
    navigator.vibrate?.([200, 100, 200, 100, 300]);
  };

  toggle.addEventListener("click", () => {
    enabled = !enabled;
    try { localStorage.setItem("courier-sound", enabled ? "1" : "0"); } catch {}
    if (enabled) { unlock(); beep(); }
    paint();
  });
  // после перезагрузки страницы звук включается первым же касанием
  addEventListener("pointerdown", () => { if (enabled) unlock(); }, { passive: true });
  paint();

  const ids = (text) => (text ? text.split(",") : []);
  let free = ids(live.dataset.free);
  let mine = ids(live.dataset.mine);

  const check = async () => {
    try {
      const response = await fetch("/courier/poll", { headers: { Accept: "application/json" } });
      if (response.status === 401) { location.href = "/courier/login"; return; }
      const data = await response.json();
      const nextFree = data.free.map(String);
      const nextMine = data.mine.map(String);
      const changed = nextFree.join() !== free.join() || nextMine.join() !== mine.join();
      if (!changed) return;
      const fresh = nextFree.some((id) => !free.includes(id));
      free = nextFree;
      mine = nextMine;
      // обновляем только список заказов: звук и настройки остаются как были
      const page = await (await fetch("/courier")).text();
      const next = new DOMParser().parseFromString(page, "text/html").getElementById("live");
      if (next) live.innerHTML = next.innerHTML;
      if (fresh && !nextMine.length) beep();
    } catch {
      // нет связи: попробуем в следующий раз
    }
  };
  setInterval(check, 10000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
})();
