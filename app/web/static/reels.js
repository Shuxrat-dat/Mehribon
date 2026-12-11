// Карусель роликов на /about: стрелки, автопрокрутка, наклон карточки за мышью, окно с плеером.
(() => {
  const section = document.querySelector(".reels");
  if (!section) return;
  const track = section.querySelector(".reels-track");
  const dialog = section.querySelector("dialog");
  const player = dialog.querySelector("iframe");
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;

  const move = (dir) => {
    const step = track.querySelector(".reel").offsetWidth + 20;
    const end = track.scrollWidth - track.clientWidth - 5;
    if (dir > 0 && track.scrollLeft >= end) track.scrollTo({ left: 0 });
    else if (dir < 0 && track.scrollLeft <= 5) track.scrollTo({ left: end });
    else track.scrollBy({ left: dir * step });
  };
  section.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", () => move(+b.dataset.step)));

  // автопрокрутка стоит, пока на карусели мышь или фокус и пока открыт ролик
  if (!calm) setInterval(() => {
    if (!document.hidden && !dialog.open && !section.matches(":hover, :focus-within")) move(1);
  }, 3500);

  track.querySelectorAll(".reel-open").forEach((button) => {
    const card = button.parentElement;
    button.addEventListener("pointermove", (e) => {
      if (calm || e.pointerType !== "mouse") return;
      const r = button.getBoundingClientRect();
      card.style.setProperty("--x", ((e.clientX - r.left) / r.width - 0.5).toFixed(3));
      card.style.setProperty("--y", ((e.clientY - r.top) / r.height - 0.5).toFixed(3));
    });
    button.addEventListener("pointerleave", () => card.removeAttribute("style"));
    button.addEventListener("click", () => {
      player.src = `https://www.instagram.com/reel/${button.dataset.code}/embed/`;
      dialog.showModal();
    });
  });
  // пустой src останавливает видео после закрытия
  dialog.addEventListener("close", () => player.removeAttribute("src"));
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
})();
