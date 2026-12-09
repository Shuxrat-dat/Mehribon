// Тема, появление блоков при прокрутке, стрелки рядов и подсветка категории в каталоге.
(() => {
  for (const button of document.querySelectorAll("[data-theme-toggle]")) {
    button.addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem("theme", next); } catch {}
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
