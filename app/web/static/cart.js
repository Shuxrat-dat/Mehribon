// Единая функция расчёта стоимости, форматирование сум, уведомления и синхронизированная очередь корзины.
(() => {
  const calcLineTotal = (unitPrice, quantity, unit = "piece") => {
    const price = Math.max(0, Math.round(Number(unitPrice) || 0));
    const qty = Number(String(quantity ?? "").replace(",", "."));
    if (!Number.isFinite(qty) || qty <= 0) return 0;
    if (unit === "kg") {
      const grams = Math.round(qty * 1000);
      return Math.floor((price * grams + 500) / 1000);
    }
    return price * Math.round(qty);
  };

  const formatMoney = (amount) =>
    `${Math.round(Number(amount) || 0)
      .toString()
      .replace(/\B(?=(\d{3})+(?!\d))/g, " ")} so‘m`;

  const formatAmount = (quantity, unit = "piece") => {
    const qty = Number(String(quantity ?? "").replace(",", ".")) || 0;
    if (unit === "kg") {
      return `${Number(qty.toFixed(3)).toString().replace(".", ",")} kg`;
    }
    return `${Math.round(qty)} dona`;
  };

  const clampInputValue = (input, writeBack = false) => {
    if (!input) return 1;
    const min = Number(input.min) || 1;
    const max = Number(input.max) || 100;
    const step = Number(input.step) || 1;
    let val = Number(String(input.value).replace(",", "."));
    if (!Number.isFinite(val) || val < min) val = min;
    if (val > max) val = max;
    val = Math.round((val - min) / step) * step + min;
    val = Math.min(max, Math.max(min, Number(val.toFixed(3))));
    if (writeBack) input.value = String(val);
    return val;
  };

  const updatePriceRoot = (root, normalizeInput = false) => {
    if (!root) return;
    const unit = root.dataset.unit || "piece";
    const checkedVariant = root.querySelector('input[name="variant"]:checked');
    const unitPrice = Number(checkedVariant?.dataset.variantPrice ?? root.dataset.unitPrice ?? 0);
    const input = root.querySelector('input[name="quantity"]');
    const qty = input ? clampInputValue(input, normalizeInput) : unit === "kg" ? 1 : 1;
    const total = calcLineTotal(unitPrice, qty, unit);
    const formatted = formatMoney(total);
    for (const el of root.querySelectorAll("[data-line-total]")) {
      el.textContent = formatted;
    }
    const barTotal = root.querySelector("[data-buy-bar-total]");
    if (barTotal) {
      barTotal.textContent = formatted;
      const amtEl = barTotal.nextElementSibling;
      if (amtEl) amtEl.textContent = `(${formatAmount(qty, unit)})`;
    }
  };

  window.MehribonPrice = {
    calcLineTotal,
    formatMoney,
    formatAmount,
    clampInputValue,
    updatePriceRoot,
  };

  for (const root of document.querySelectorAll("[data-price-root]")) {
    updatePriceRoot(root, false);
  }

  document.addEventListener("input", (event) => {
    const root = event.target.closest?.("[data-price-root]");
    if (root && event.target.matches('input[name="quantity"]')) {
      updatePriceRoot(root, false);
    }
  });

  document.addEventListener("change", (event) => {
    const root = event.target.closest?.("[data-price-root]");
    if (root && event.target.matches('input[name="quantity"], input[name="variant"]')) {
      updatePriceRoot(root, true);
    }
  });

  // --- Уведомление об успешном добавлении ---
  let toastEl = null;
  let toastTimer = null;
  const showToast = (message, isError = false) => {
    if (!toastEl) {
      toastEl = document.createElement("div");
      toastEl.className = "cart-toast";
      toastEl.setAttribute("role", "status");
      toastEl.setAttribute("aria-live", "polite");
      document.body.append(toastEl);
    }
    toastEl.textContent = message;
    toastEl.classList.toggle("is-error", isError);
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2800);
  };

  // --- Корзина (drawer и страница /cart) ---
  const drawer = document.getElementById("cart-drawer");
  const body = drawer?.querySelector("[data-cart-body]");
  const pageLines = document.querySelector("[data-cart-page-lines]");
  const checkoutWrap = document.querySelector("[data-cart-checkout]");

  const showCount = (count, bump = true) => {
    const num = Number(count) || 0;
    for (const badge of document.querySelectorAll("[data-cart-count]")) {
      badge.textContent = num;
      badge.hidden = !num;
    }
    for (const link of document.querySelectorAll("[data-cart-link]")) {
      link.setAttribute("aria-label", `Savat: ${num}`);
      if (bump) {
        link.classList.remove("bump");
        void link.offsetWidth;
        link.classList.add("bump");
      }
    }
  };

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
      left: `${from.left}px`,
      top: `${from.top}px`,
      width: `${from.width}px`,
      height: `${from.height}px`,
    });
    document.body.append(ghost);
    const dx = to.left + to.width / 2 - (from.left + from.width / 2);
    const dy = to.top + to.height / 2 - (from.top + from.height / 2);
    ghost
      .animate(
        [
          { transform: "translate(0, 0) scale(1)" },
          { transform: `translate(${dx * 0.45}px, ${dy * 0.45 - 90}px) scale(.55)`, offset: 0.5 },
          { transform: `translate(${dx}px, ${dy}px) scale(.06)`, opacity: 0.3 },
        ],
        { duration: 750, easing: "cubic-bezier(.45,0,.75,.4)" }
      )
      .finished.then(() => ghost.remove());
  };

  const loadDrawer = async () => {
    const response = await fetch("/cart/drawer");
    if (!response.ok) throw new Error(response.status);
    body.innerHTML = await response.text();
    showCount(response.headers.get("X-Cart-Count"), false);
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

  // оптимистичный мгновенный пересчёт строк и итоговой суммы корзины: Σ (price × quantity)
  const recalcCartContainer = (container) => {
    let total = 0;
    let count = 0;
    for (const row of container.querySelectorAll("[data-cart-line]")) {
      const unit = row.dataset.unit || "piece";
      const unitPrice = Number(row.dataset.unitPrice) || 0;
      const rawQty = Number(row.dataset.qty) || 0;
      const qtyForCalc = unit === "kg" ? rawQty / 1000 : rawQty;
      const rowTotal = calcLineTotal(unitPrice, qtyForCalc, unit);
      total += rowTotal;
      count += unit === "kg" ? 1 : Math.round(rawQty);
      const amountEl = row.querySelector("[data-line-amount]");
      if (amountEl) amountEl.textContent = formatAmount(qtyForCalc, unit);
      const totalEl = row.querySelector("[data-line-total]");
      if (totalEl) totalEl.textContent = formatMoney(rowTotal);
      const num = row.dataset.lineNumber;
      const rLine = container.querySelector(`[data-receipt-line="${num}"]`);
      if (rLine) {
        const label = rLine.querySelector("[data-receipt-label]");
        const name = row.querySelector("p.font-bold")?.textContent || "";
        if (label) label.textContent = `${name} × ${formatAmount(qtyForCalc, unit)}`;
        const rTotal = rLine.querySelector("[data-receipt-total]");
        if (rTotal) rTotal.textContent = formatMoney(rowTotal);
      }
    }
    const totalNode = container.querySelector("[data-cart-total]");
    if (totalNode) totalNode.textContent = formatMoney(total);
    showCount(count, false);
  };

  const applyOptimisticCartUpdate = (container, form, action, delta) => {
    const row = form.closest("[data-cart-line]");
    if (!row) return;
    const num = row.dataset.lineNumber;
    if (action.endsWith("/remove")) {
      row.remove();
      container.querySelector(`[data-receipt-line="${num}"]`)?.remove();
      recalcCartContainer(container);
      return;
    }
    const cur = Number(row.dataset.qty) || 1;
    const min = Number(row.dataset.minQty) || 1;
    const max = Number(row.dataset.maxQty) || 100;
    const step = Number(row.dataset.stepQty) || 1;
    const next = Math.min(max, Math.max(min, cur + delta * step));
    row.dataset.qty = String(next);
    recalcCartContainer(container);
  };

  const refreshPromoAndDelivery = () => {
    const promoInput = document.getElementById("promo");
    const promoResult = document.querySelector("[data-promo-result]");
    if (promoInput?.value.trim() && promoResult?.textContent.trim()) {
      document.querySelector("[data-promo-check]")?.click();
    }
    const quoteEl = document.getElementById("quote");
    if (quoteEl?.textContent.trim()) {
      document.dispatchEvent(new CustomEvent("mehribon:cart-updated"));
    }
  };

  // последовательная очередь запросов, чтобы быстрые клики + / - не терялись
  let cartQueue = Promise.resolve();
  let pendingMutations = 0;

  document.addEventListener("submit", async (event) => {
    const form = event.target;
    const quick = form.matches("form[data-quick]");
    const inDrawer = Boolean(body?.contains(form));
    const inCartPage = Boolean(pageLines?.contains(form));
    if (!quick && !inDrawer && !inCartPage) return;

    event.preventDefault();
    const button = event.submitter ?? form.querySelector("button:not([type])");

    if (quick) {
      const root = form.closest("[data-price-root]");
      const qtyInput = form.querySelector('input[name="quantity"]');
      if (qtyInput && qtyInput.type !== "hidden") clampInputValue(qtyInput, true);
      if (root) updatePriceRoot(root, false);

      const data = new FormData(form);
      const unit = root?.dataset.unit || "piece";
      const unitPrice = Number(root?.dataset.unitPrice || 0);
      const productName = root?.dataset.productName || "Mahsulot";
      const qty = Number(data.get("quantity") || 1);
      const addedSum = calcLineTotal(unitPrice, qty, unit);

      if (button) button.disabled = true;
      try {
        const response = await fetch(form.getAttribute("action"), {
          method: "POST",
          headers: { Accept: "application/json" },
          body: new URLSearchParams(data),
        });
        const payload = await response.json();
        if (!response.ok) {
          showToast(payload.error || "Savatga qo‘shib bo‘lmadi", true);
          return;
        }
        flyToCart(form);
        showCount(payload.count, true);
        const cartTotalHeader = response.headers.get("X-Cart-Total");
        const totalText = cartTotalHeader ? ` · Jami: ${formatMoney(cartTotalHeader)}` : "";
        showToast(`✓ ${productName} (${formatAmount(qty, unit)}) — ${formatMoney(addedSum)}${totalText}`);
        if (button) {
          const label = (button.dataset.label ??= button.textContent);
          button.textContent = "Qo‘shildi ✓";
          setTimeout(() => {
            button.textContent = label;
          }, 1000);
        }
      } catch {
        form.submit();
      } finally {
        if (button) button.disabled = false;
      }
      return;
    }

    // изменение количества / удаление в drawer или на странице /cart
    const container = inDrawer ? body : pageLines;
    const action = form.getAttribute("action") || "";
    const data = new FormData(form);
    if (button?.name) data.set(button.name, button.value);
    data.set("in_drawer", inDrawer ? "1" : "0");
    const delta = Number(data.get("delta") || 0);

    applyOptimisticCartUpdate(container, form, action, delta);

    pendingMutations += 1;
    cartQueue = cartQueue
      .then(async () => {
        const response = await fetch(action, {
          method: "POST",
          headers: { "X-Cart-Partial": "1" },
          body: new URLSearchParams(data),
        });
        if (!response.ok) throw new Error(response.status);
        const html = await response.text();
        pendingMutations -= 1;
        if (pendingMutations === 0) {
          container.innerHTML = html;
          const cnt = Number(response.headers.get("X-Cart-Count") || 0);
          showCount(cnt, false);
          if (inCartPage) {
            if (checkoutWrap) checkoutWrap.hidden = cnt === 0;
            refreshPromoAndDelivery();
          }
        }
      })
      .catch(() => {
        pendingMutations = Math.max(0, pendingMutations - 1);
        form.submit();
      });
  });
})();

// промокод: проверка до отправки заказа
document.querySelector("[data-promo-check]")?.addEventListener("click", async () => {
  const input = document.getElementById("promo");
  const result = document.querySelector("[data-promo-result]");
  if (!input.value.trim()) {
    input.focus();
    return;
  }
  const response = await fetch("/cart/promo", { method: "POST", body: new URLSearchParams({ promo: input.value }) });
  const data = await response.json().catch(() => ({ text: "Tekshirib bo‘lmadi", ok: false }));
  result.textContent = `${data.ok ? "✓" : "✕"} ${data.text}`;
});

// кнопка оформления: для наличных — «подтвердить», для онлайн-оплаты — «подтвердить и оплатить»
document.querySelectorAll('input[name="payment"]').forEach((radio) => {
  radio.addEventListener("change", () => {
    const button = document.querySelector("[data-pay-button]");
    if (button) {
      button.textContent = radio.value === "cash" ? "Buyurtmani tasdiqlash" : "Buyurtmani tasdiqlash va to‘lash";
    }
  });
});
