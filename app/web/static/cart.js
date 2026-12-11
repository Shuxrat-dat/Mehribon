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
      showCount((await response.json()).count);
      const label = (button.dataset.label ??= button.textContent);
      button.textContent = "Qo‘shildi ✓";
      setTimeout(() => { button.textContent = label; }, 1000);
    } catch {
      form.submit(); // ошибку покажет обычная страница
    }
    button.disabled = false;
  });
})();
