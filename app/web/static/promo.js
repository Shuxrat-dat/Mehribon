// Новогодняя акция: заставка при входе сворачивается в коробку, коробка открывается свайпом или нажатием.
(() => {
  const splash = document.getElementById("promo-splash");
  const panel = document.getElementById("promo-panel");
  const gift = document.getElementById("gift");
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const showGift = () => { gift.hidden = false; };

  const collapse = () => {
    if (!splash.open || splash.classList.contains("closing")) return;
    const done = () => { splash.close(); showGift(); };
    if (still) return done();
    splash.classList.add("closing");
    setTimeout(done, 800);
  };

  let seen = false;
  try { seen = sessionStorage.getItem("promo") === "1"; sessionStorage.setItem("promo", "1"); } catch {}
  if (seen) {
    showGift();
  } else {
    const images = [...splash.querySelectorAll("img[data-src]")]; // логотип уже со своим src
    images.forEach((image) => { image.src = image.dataset.src; }); // постер грузится только когда заставка нужна
    splash.showModal();
    // анимация и таймер стартуют, когда картинка уже загрузилась
    Promise.all(images.map((image) => image.decode().catch(() => {}))).then(() => {
      splash.classList.add("play");
      for (let i = 0; !still && i < 24; i++) {
        const piece = splash.appendChild(document.createElement("i"));
        piece.className = "confetti";
        piece.style.left = `${Math.random() * 100}%`;
        piece.style.animationDelay = `${2 + Math.random() * 4}s`;
        piece.style.animationDuration = `${3 + Math.random() * 3}s`;
      }
      // сама сворачивается, только пока человек ничего не трогает
      const timer = setTimeout(collapse, 15000);
      for (const type of ["pointerdown", "wheel", "keydown", "touchstart"]) {
        splash.addEventListener(type, () => clearTimeout(timer), { once: true, passive: true });
      }
    });
  }
  splash.querySelector("[data-close]").addEventListener("click", collapse);
  splash.addEventListener("cancel", (event) => { event.preventDefault(); collapse(); });

  // свайп: насколько далеко палец ушёл по горизонтали
  const swipe = (element, handler) => {
    let start = null;
    element.addEventListener("pointerdown", (event) => { start = event.clientX; });
    element.addEventListener("pointerup", (event) => {
      if (start !== null) handler(event.clientX - start);
      start = null;
    });
  };
  const open = () => { if (!panel.open) panel.showModal(); };
  gift.addEventListener("click", open);
  // палец уезжает с кнопки во время свайпа: без захвата она не узнает, где он отпущен
  gift.addEventListener("pointerdown", (event) => gift.setPointerCapture(event.pointerId));
  swipe(gift, (dx) => { if (dx > 30) open(); });
  swipe(panel, (dx) => { if (dx < -80) panel.close(); });
  panel.querySelector("[data-close]").addEventListener("click", () => panel.close());
  panel.addEventListener("click", (event) => { if (event.target === panel) panel.close(); });
})();
