// Добавление в корзину без перехода со страницы. Без JavaScript формы работают как обычно.
(() => {
  const badge = document.getElementById("cart-count");
  document.addEventListener("submit", async (event) => {
    const form = event.target;
    // только кнопки на карточках: со страницы товара клиент идёт в корзину
    if (!form.matches("form[data-quick]")) return;
    event.preventDefault();
    const button = form.querySelector("button");
    button.disabled = true;
    const label = (button.dataset.label ??= button.textContent);
    try {
      const response = await fetch(form.action, {
        method: "POST",
        headers: { Accept: "application/json" },
        body: new URLSearchParams(new FormData(form)),
      });
      const { count } = await response.json();
      badge.textContent = count;
      badge.hidden = false;
      badge.parentElement.setAttribute("aria-label", `Savat: ${count}`);
      // кнопка корзины «подпрыгивает», чтобы было видно, куда ушёл товар
      badge.parentElement.classList.remove("bump");
      void badge.parentElement.offsetWidth;
      badge.parentElement.classList.add("bump");
      button.textContent = "Qo‘shildi ✓";
      setTimeout(() => { button.textContent = label; }, 1000);
    } catch {
      form.submit(); // ошибку покажет обычная страница
    }
    button.disabled = false;
  });
})();
