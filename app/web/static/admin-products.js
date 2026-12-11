// Админка товаров: доска карточек (порядок, переключатели, цена) и удобства формы.
(() => {
  const toast = document.querySelector("[data-saved]");
  let toastTimer;
  const say = (text, bad = false) => {
    if (!toast) return;
    toast.textContent = text;
    toast.classList.toggle("bad", bad);
    toast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toast.classList.remove("show"), 1600);
  };
  const post = (url, data) =>
    fetch(url, { method: "POST", body: new URLSearchParams(data), credentials: "same-origin" });

  const board = document.querySelector("[data-board]");
  if (board) {
    const cards = () => [...board.querySelectorAll("[data-id]")];
    const renumber = () => cards().forEach((card, i) => { card.querySelector("[data-place]").textContent = i + 1; });
    let saved = cards().map((card) => card.dataset.id).join(",");
    const saveOrder = async () => {
      const ids = cards().map((card) => card.dataset.id).join(",");
      if (ids === saved) return;
      const response = await post(board.dataset.orderUrl, { ids });
      if (response.ok) { saved = ids; say("Tartib saqlandi ✓"); } else say("Saqlanmadi, sahifani yangilang", true);
    };

    // стрелки: на шаг вперёд или назад
    board.addEventListener("click", (event) => {
      const button = event.target.closest("[data-move]");
      if (!button) return;
      const card = button.closest("[data-id]");
      const step = Number(button.dataset.move);
      const other = step < 0 ? card.previousElementSibling : card.nextElementSibling;
      if (!other) return;
      if (step < 0) other.before(card); else other.after(card);
      renumber();
      saveOrder();
      button.focus();
    });

    // перетаскивание за ✥ мышью или пальцем
    board.addEventListener("pointerdown", (event) => {
      const handle = event.target.closest("[data-handle]");
      if (!handle) return;
      event.preventDefault();
      const card = handle.closest("[data-id]");
      handle.setPointerCapture(event.pointerId);
      card.classList.add("dragging");
      const move = (e) => {
        const over = document.elementsFromPoint(e.clientX, e.clientY)
          .map((el) => el.closest?.("[data-id]")).find((el) => el && el !== card && board.contains(el));
        if (over) {
          const list = cards();
          if (list.indexOf(card) < list.indexOf(over)) over.after(card); else over.before(card);
          renumber();
        }
        // у края экрана страница сама прокручивается
        if (e.clientY < 70) scrollBy(0, -12);
        else if (e.clientY > innerHeight - 70) scrollBy(0, 12);
      };
      const stop = () => {
        card.classList.remove("dragging");
        handle.removeEventListener("pointermove", move);
        handle.removeEventListener("pointerup", stop);
        handle.removeEventListener("pointercancel", stop);
        saveOrder();
      };
      handle.addEventListener("pointermove", move);
      handle.addEventListener("pointerup", stop);
      handle.addEventListener("pointercancel", stop);
    });

    // «Saytda» и «Xit»
    board.addEventListener("change", async (event) => {
      const box = event.target.closest("[data-toggle]");
      if (!box) return;
      const card = box.closest("[data-id]");
      const response = await post(board.dataset.toggleUrl, {
        product_id: card.dataset.id, field: box.dataset.toggle, value: box.checked ? "1" : "0",
      });
      if (!response.ok) { box.checked = !box.checked; say("Saqlanmadi", true); return; }
      if (box.dataset.toggle === "is_active") card.classList.toggle("off", !box.checked);
      if (box.dataset.toggle === "sold_out") card.classList.toggle("sold", box.checked);
      say("Saqlandi ✓");
    });

    // цена: Enter или уход из поля
    const savePrice = async (input) => {
      if (input.value === input.defaultValue) return;
      const card = input.closest("[data-id]");
      const response = await post(board.dataset.priceUrl, { product_id: card.dataset.id, price: input.value });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) { say(data.error || "Saqlanmadi", true); input.value = input.defaultValue; return; }
      input.value = input.defaultValue = data.price;
      say(`Narx: ${data.text} ✓`);
    };
    board.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && event.target.matches("[data-price]")) { event.preventDefault(); event.target.blur(); }
    });
    board.addEventListener("focusout", (event) => {
      if (event.target.matches("[data-price]")) savePrice(event.target);
    });
  }

  // форма: категория из вкладки, с которой пришли
  const category = new URLSearchParams(location.search).get("category");
  const select = document.querySelector('select[name="category"]');
  if (select && category && !location.pathname.includes("/edit/")) select.value = category;

  // форма: фото видно сразу — текущее и только что выбранное
  const file = document.querySelector('input[type="file"][name="image_path"]');
  if (file) {
    const preview = document.createElement("img");
    preview.alt = "";
    preview.style.cssText = "display:block;width:160px;height:160px;object-fit:cover;border-radius:12px;margin:.5rem 0";
    if (window.productPhoto) preview.src = window.productPhoto; else preview.hidden = true;
    file.before(preview);
    file.addEventListener("change", () => {
      const chosen = file.files[0];
      if (!chosen) return;
      preview.src = URL.createObjectURL(chosen);
      preview.hidden = false;
    });
  }
})();
