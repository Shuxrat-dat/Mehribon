// Тема, появление блоков при прокрутке, стрелки рядов и подсветка категории в каталоге.
(() => {
  for (const button of document.querySelectorAll("[data-theme-toggle]")) {
    button.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("theme", next); } catch {}
    });
  }

  // «+» и «−» на карточках товара
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-qty]");
    if (!button) return;
    const input = button.parentElement.querySelector("input");
    if (!input) return;
    Number(button.dataset.qty) > 0 ? input.stepUp() : input.stepDown();
    window.MehribonPrice?.clampInputValue(input, true);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });

  // избранное живёт в браузере: регистрации у клиентов нет
  let favorites = [];
  try { favorites = JSON.parse(localStorage.getItem("favorites")) || []; } catch {}
  const showFavorites = () => {
    for (const button of document.querySelectorAll("[data-fav]")) {
      button.setAttribute("aria-pressed", favorites.includes(button.dataset.fav));
    }
    const list = document.querySelector("[data-fav-list]");
    if (!list) return;
    let shown = 0;
    for (const card of list.querySelectorAll("[data-product]")) {
      card.hidden = !favorites.includes(card.dataset.product);
      if (!card.hidden) shown += 1;
    }
    document.querySelector("[data-fav-empty]").hidden = shown > 0;
  };
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-fav]");
    if (!button) return;
    const id = button.dataset.fav;
    favorites = favorites.includes(id) ? favorites.filter((item) => item !== id) : [...favorites, id];
    try { localStorage.setItem("favorites", JSON.stringify(favorites)); } catch {}
    showFavorites();
  });
  showFavorites();

  // на телефоне «Katalog» открывает список категорий
  const catalog = document.getElementById("catalog-menu");
  document.querySelector("[data-catalog-open]")?.addEventListener("click", (event) => {
    if (!catalog) return;
    event.preventDefault();
    catalog.showModal();
  });
  // нажатие на затемнение закрывает панель
  for (const drawer of document.querySelectorAll("#catalog-menu, #cart-drawer")) {
    drawer.addEventListener("click", (event) => {
      if (event.target === drawer) drawer.close();
    });
  }

  // числа в кабинетах «набегают» от нуля до значения
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
    for (const el of document.querySelectorAll(".kpi b")) {
      const match = el.textContent.match(/^(\D*)(\d[\d\s]*)(.*)$/);
      if (!match) continue;
      const target = Number(match[2].replace(/\s/g, ""));
      const started = performance.now();
      const tick = (now) => {
        const progress = Math.min((now - started) / 900, 1);
        const value = Math.round(target * (1 - (1 - progress) ** 3));
        el.textContent = match[1] + value.toLocaleString("ru-RU") + match[3];
        if (progress < 1) requestAnimationFrame(tick);
        else el.textContent = match[0];
      };
      requestAnimationFrame(tick);
    }
  }

  const reveal = [...document.querySelectorAll(".reveal")];
  if ("IntersectionObserver" in window) {
    const watcher = new IntersectionObserver((entries) => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue;
        entry.target.classList.add("seen");
        watcher.unobserve(entry.target);
      }
    }, { rootMargin: "0px 0px -8% 0px" });
    reveal.forEach((el) => watcher.observe(el));
  } else {
    reveal.forEach((el) => el.classList.add("seen"));
  }

  for (const slider of document.querySelectorAll("[data-slider]")) {
    const row = slider.querySelector("ul");
    const arrows = slider.querySelectorAll("[data-step]");
    if (row.classList.contains("showcase")) row.scrollLeft = 0;
    const update = () => {
      const max = row.scrollWidth - row.clientWidth - 2;
      arrows[0].hidden = row.scrollLeft <= 2;
      arrows[1].hidden = row.scrollLeft >= max;
    };
    for (const arrow of arrows) {
      arrow.addEventListener("click", () => {
        row.scrollBy({ left: arrow.dataset.step * row.clientWidth, behavior: "smooth" });
      });
    }
    row.addEventListener("scroll", update, { passive: true });
    addEventListener("resize", update);
    update();
  }

  // движение: только без «уменьшить движение»; курсор и магниты только для мыши
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const mouse = matchMedia("(hover: hover) and (pointer: fine)").matches;
  const heroPhoto = document.querySelector(".hero-photo");
  if (heroPhoto && !calm) {
    let queued = false;
    addEventListener("scroll", () => {
      if (queued || scrollY > innerHeight * 1.2) return;
      queued = true;
      requestAnimationFrame(() => {
        queued = false;
        heroPhoto.style.setProperty("--py", `${Math.round(scrollY * 0.12)}px`);
      });
    }, { passive: true });
  }
  // страница товара: полоса «цена + в корзину», пока основная кнопка не видна
  const buyBar = document.querySelector("[data-buy-bar]");
  const buyMain = document.querySelector("[data-buy-main]");
  if (buyBar && buyMain && "IntersectionObserver" in window) {
    new IntersectionObserver(([entry]) => {
      // только когда кнопку уже прокрутили вверх, а не пока она ещё ниже экрана
      buyBar.classList.toggle("show", !entry.isIntersecting && entry.boundingClientRect.top < 0);
    }).observe(buyMain);
  }

  // в 3D-конструкторе курсор и магниты мешали бы крутить торт
  if (mouse && !calm && !document.getElementById("editor")) {
    for (const el of document.querySelectorAll(".btn, .btn-light, .btn-quiet, .btn-gold, .header-cart")) {
      el.addEventListener("pointermove", (event) => {
        const box = el.getBoundingClientRect();
        el.style.setProperty("--mx", `${(event.clientX - box.left - box.width / 2) * 0.2}px`);
        el.style.setProperty("--my", `${(event.clientY - box.top - box.height / 2) * 0.3}px`);
      });
      el.addEventListener("pointerleave", () => {
        el.style.removeProperty("--mx");
        el.style.removeProperty("--my");
      });
    }
    const cursor = document.createElement("div");
    cursor.className = "cursor";
    cursor.setAttribute("aria-hidden", "true");
    document.body.append(cursor);
    let x = 0, y = 0, frame = 0;
    addEventListener("pointermove", (event) => {
      x = event.clientX;
      y = event.clientY;
      cursor.classList.add("on");
      cursor.classList.toggle("over", Boolean(event.target.closest?.("a, button, input, select, textarea, label, summary")));
      frame ||= requestAnimationFrame(() => {
        frame = 0;
        cursor.style.transform = `translate3d(${x}px, ${y}px, 0)`;
      });
    }, { passive: true });
    document.documentElement.addEventListener("pointerleave", () => cursor.classList.remove("on"));
  }

  const chips = [...document.querySelectorAll(".chip")];
  if (!chips.length) return;
  const row = chips[0].closest("ul");
  let marked;
  const mark = () => {
    let current = chips[0];
    for (const chip of chips) {
      const section = document.getElementById(chip.hash.slice(1));
      if (section.getBoundingClientRect().top < innerHeight / 2) current = chip;
    }
    // последняя короткая категория может не дойти до середины экрана
    if (scrollY > 0 && innerHeight + scrollY >= document.body.scrollHeight - 2) current = chips.at(-1);
    if (current === marked) return;
    marked = current;
    for (const chip of chips) chip.toggleAttribute("aria-current", chip === current);
    // выбранная категория не должна оставаться за краем ленты
    row.scrollLeft += current.getBoundingClientRect().left - row.getBoundingClientRect().left - 20;
  };
  addEventListener("scroll", mark, { passive: true });
  mark();
})();
