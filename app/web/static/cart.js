// Добавление в корзину и выезжающая корзина. Без JavaScript формы и ссылки работают как обычно.
(() => {
  const drawer = document.getElementById("cart-drawer");
  const body = drawer?.querySelector("[data-cart-body]");

  const showCount = (count) => {
    for (const badge of document.querySelectorAll("[data-cart-count]")) {
      badge.textContent = count;
      badge.hidden = !Number(count);
    }
    for (const link of document.querySelectorAll("[data-cart-link]")) {
      link.setAttribute("aria-label", `Savat: ${count}`);
      // кнопка корзины «подпрыгивает», чтобы было видно, куда ушёл товар
      link.classList.remove("bump");
      void link.offsetWidth;
      link.classList.add("bump");
    }
  };

  // фото товара улетает в корзину; при «уменьшить движение» не летит
  const flyToCart = (form) => {
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    const image = form.closest(".card, .showcase-item")?.querySelector("img");
    const target = [...document.querySelectorAll("[data-cart-link]")].find((el) => el.getClientRects().length);
    if (!image || !target) return;
    const from = image.getBoundingClientRect();
    const to = target.getBoundingClientRect();
    const ghost = image.cloneNode();
    ghost.className = "fly";
    ghost.alt = "";
    Object.assign(ghost.style, {
      left: `${from.left}px`, top: `${from.top}px`, width: `${from.width}px`, height: `${from.height}px`,
    });
    document.body.append(ghost);
    const dx = to.left + to.width / 2 - (from.left + from.width / 2);
    const dy = to.top + to.height / 2 - (from.top + from.height / 2);
    ghost.animate([
      { transform: "translate(0, 0) scale(1)" },
      { transform: `translate(${dx * 0.45}px, ${dy * 0.45 - 90}px) scale(.55)`, offset: 0.5 },
      { transform: `translate(${dx}px, ${dy}px) scale(.06)`, opacity: 0.3 },
    ], { duration: 750, easing: "cubic-bezier(.45,0,.75,.4)" }).finished.then(() => ghost.remove());
  };

  const loadDrawer = async () => {
    const response = await fetch("/cart/drawer");
    if (!response.ok) throw new Error(response.status);
    body.innerHTML = await response.text();
    showCount(response.headers.get("X-Cart-Count"));
  };

  document.addEventListener("click", async (event) => {
    const link = event.target.closest("[data-cart-open]");
    if (!link || !drawer) return;
    event.preventDefault();
    try {
      await loadDrawer();
      drawer.showModal();
    } catch {
      location.href = "/cart";
    }
  });

  document.addEventListener("submit", async (event) => {
    const form = event.target;
    const quick = form.matches("form[data-quick]");
    const inDrawer = body?.contains(form);
    if (!quick && !inDrawer) return;
    event.preventDefault();
    const data = new FormData(form);
    const button = event.submitter ?? form.querySelector("button:not([type])");
    // у кнопок «+» и «−» значение передаёт сама нажатая кнопка
    if (button.name) data.set(button.name, button.value);
    button.disabled = true;
    try {
      const response = await fetch(form.getAttribute("action"), {
        method: "POST",
        headers: quick ? { Accept: "application/json" } : {},
        body: new URLSearchParams(data),
        redirect: quick ? "follow" : "manual",
      });
      if (inDrawer) {
        await loadDrawer();
        return;
      }
      const { count } = await response.json();
      flyToCart(form);
      showCount(count);
      const label = (button.dataset.label ??= button.textContent);
      button.textContent = "Qo‘shildi ✓";
      setTimeout(() => { button.textContent = label; }, 1000);
    } catch {
      form.submit(); // ошибку покажет обычная страница
    }
    button.disabled = false;
  });
})();

// промокод: проверка до отправки заказа
document.querySelector("[data-promo-check]")?.addEventListener("click", async () => {
  const input = document.getElementById("promo");
  const result = document.querySelector("[data-promo-result]");
  if (!input.value.trim()) { input.focus(); return; }
  const response = await fetch("/cart/promo", { method: "POST", body: new URLSearchParams({ promo: input.value }) });
  const data = await response.json().catch(() => ({ text: "Tekshirib bo‘lmadi", ok: false }));
  // знак вместо цвета: читается в светлой и тёмной теме
  result.textContent = `${data.ok ? "✓" : "✕"} ${data.text}`;
});
