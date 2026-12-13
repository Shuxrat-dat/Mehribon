// Бесконечная карусель Instagram Reels: автопрокрутка на rAF, остановка и воспроизведение по hover/tap,
// раздельное управление звуком (всегда не более одного видео со звуком) и ленивая загрузка.
(() => {
  const section = document.querySelector(".ig-section");
  if (!section || section.dataset.igInit) return;
  section.dataset.igInit = "1";

  const viewport = section.querySelector(".ig-viewport");
  const track = section.querySelector(".ig-track");
  const cards = Array.from(track.querySelectorAll(".ig-card"));
  if (!cards.length) return;

  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const perSet = Math.floor(cards.length / 3);

  let setWidth = 0;
  let virtualX = 0;
  let rafId = null;
  let stepRafId = null;
  let lastTime = 0;
  let isInView = true;
  let isHovering = false;
  let isTouching = false;
  let activeCard = null;
  let scrollSettleTimer = null;
  let dragStartX = 0;
  let dragMoved = false;

  const getSetWidth = () =>
    perSet > 0 && cards[perSet] ? cards[perSet].offsetLeft - cards[0].offsetLeft : 0;

  const getCardStep = () =>
    cards[1] ? cards[1].offsetLeft - cards[0].offsetLeft : cards[0].offsetWidth + 20;

  const syncLayout = (resetToMiddle = false) => {
    const nextWidth = getSetWidth();
    if (!nextWidth) return;
    if (resetToMiddle || !setWidth) {
      setWidth = nextWidth;
      virtualX = setWidth;
      track.scrollLeft = virtualX;
      return;
    }
    const ratio = virtualX / setWidth;
    setWidth = nextWidth;
    virtualX = ratio * setWidth;
    track.scrollLeft = virtualX;
  };

  const wrapIfNeeded = () => {
    if (!setWidth) return;
    if (virtualX >= setWidth * 2) {
      virtualX -= setWidth;
      track.scrollLeft = virtualX;
    } else if (virtualX < setWidth * 0.4) {
      virtualX += setWidth;
      track.scrollLeft = virtualX;
    }
  };

  const shouldAutoScroll = () =>
    !calm &&
    isInView &&
    !document.hidden &&
    !isHovering &&
    !isTouching &&
    !activeCard &&
    stepRafId === null &&
    setWidth > 0;

  const stopLoop = () => {
    if (rafId !== null) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
  };

  const tick = (now) => {
    if (!shouldAutoScroll()) {
      rafId = null;
      return;
    }
    const dt = Math.min((now - lastTime) / 1000, 0.05);
    lastTime = now;
    const speed = window.innerWidth < 768 ? 32 : 44;
    virtualX += speed * dt;
    track.scrollLeft = virtualX;
    wrapIfNeeded();
    rafId = requestAnimationFrame(tick);
  };

  const startLoop = () => {
    if (rafId !== null || !shouldAutoScroll()) return;
    lastTime = performance.now();
    rafId = requestAnimationFrame(tick);
  };

  // плавная прокрутка по кнопкам без конфликта с автодвижением
  const animateBy = (delta) => {
    if (stepRafId !== null) {
      cancelAnimationFrame(stepRafId);
      stepRafId = null;
    }
    stopLoop();
    const startX = track.scrollLeft;
    virtualX = startX;
    if (calm) {
      virtualX = startX + delta;
      track.scrollLeft = virtualX;
      wrapIfNeeded();
      return;
    }
    const duration = 420;
    const t0 = performance.now();
    const stepTick = (now) => {
      const p = Math.min((now - t0) / duration, 1);
      const eased = 1 - Math.pow(1 - p, 3);
      virtualX = startX + delta * eased;
      track.scrollLeft = virtualX;
      if (p < 1) {
        stepRafId = requestAnimationFrame(stepTick);
      } else {
        stepRafId = null;
        wrapIfNeeded();
        startLoop();
      }
    };
    stepRafId = requestAnimationFrame(stepTick);
  };

  section.querySelectorAll("[data-ig-step]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const dir = Number(btn.dataset.igStep) || 1;
      animateBy(dir * getCardStep());
    });
  });

  // управление видео и звуком
  const ensureSrc = (video) => {
    if (!video.getAttribute("src") && video.dataset.src) {
      video.src = video.dataset.src;
      video.preload = "metadata";
    }
  };

  const setSoundUi = (card, unmuted) => {
    card.classList.toggle("is-unmuted", unmuted);
    const btn = card.querySelector(".ig-sound");
    if (btn) {
      btn.setAttribute("aria-pressed", unmuted ? "true" : "false");
      btn.setAttribute("aria-label", unmuted ? "Ovozni o‘chirish" : "Ovozni yoqish");
    }
  };

  const muteAll = (exceptCard = null) => {
    cards.forEach((card) => {
      if (card === exceptCard) return;
      const v = card.querySelector(".ig-video");
      if (v) v.muted = true;
      setSoundUi(card, false);
    });
  };

  const deactivateCard = (card) => {
    if (!card) return;
    const v = card.querySelector(".ig-video");
    card.classList.remove("is-active", "is-playing");
    if (v) {
      v.pause();
      v.muted = true;
      try {
        v.currentTime = 0;
      } catch {
        // игнорируем, если метаданные ещё не загружены
      }
    }
    setSoundUi(card, false);
    if (activeCard === card) {
      activeCard = null;
      startLoop();
    }
  };

  const activateCard = (card) => {
    if (!card) return;
    if (activeCard && activeCard !== card) deactivateCard(activeCard);
    muteAll();
    activeCard = card;
    card.classList.add("is-active");
    stopLoop();
    const v = card.querySelector(".ig-video");
    if (v) {
      ensureSrc(v);
      v.muted = true;
      setSoundUi(card, false);
      const p = v.play();
      if (p && typeof p.catch === "function") p.catch(() => {});
    }
  };

  cards.forEach((card) => {
    const video = card.querySelector(".ig-video");
    const soundBtn = card.querySelector(".ig-sound");

    if (video) {
      video.addEventListener("playing", () => {
        if (card.classList.contains("is-active")) card.classList.add("is-playing");
      });
      video.addEventListener("pause", () => {
        card.classList.remove("is-playing");
      });
    }

    card.addEventListener("pointerenter", (e) => {
      if (e.pointerType !== "mouse") return;
      isHovering = true;
      activateCard(card);
    });

    card.addEventListener("pointerleave", (e) => {
      if (e.pointerType !== "mouse") return;
      if (activeCard === card) deactivateCard(card);
    });

    card.addEventListener("click", (e) => {
      if (e.target.closest(".ig-sound") || dragMoved) return;
      if (e.pointerType === "mouse" && activeCard === card) return;
      if (activeCard === card) deactivateCard(card);
      else activateCard(card);
    });

    if (soundBtn) {
      soundBtn.addEventListener("click", (e) => {
        e.stopPropagation();
        if (activeCard !== card) activateCard(card);
        if (!video) return;
        const willUnmute = video.muted;
        if (willUnmute) {
          muteAll(card);
          video.muted = false;
          setSoundUi(card, true);
          if (video.paused) {
            const p = video.play();
            if (p && typeof p.catch === "function") p.catch(() => {});
          }
        } else {
          video.muted = true;
          setSoundUi(card, false);
        }
      });
    }
  });

  viewport.addEventListener("pointerenter", (e) => {
    if (e.pointerType !== "mouse") return;
    isHovering = true;
    stopLoop();
  });

  viewport.addEventListener("pointerleave", (e) => {
    if (e.pointerType !== "mouse") return;
    isHovering = false;
    if (activeCard) deactivateCard(activeCard);
    startLoop();
  });

  // touch-свайпы и синхронизация scrollLeft после инерции
  track.addEventListener("pointerdown", (e) => {
    dragStartX = e.clientX;
    dragMoved = false;
    if (e.pointerType !== "mouse") {
      isTouching = true;
      stopLoop();
    }
  });

  track.addEventListener("pointermove", (e) => {
    if (Math.abs(e.clientX - dragStartX) > 8) dragMoved = true;
  });

  const endTouch = () => {
    if (!isTouching) return;
    isTouching = false;
    virtualX = track.scrollLeft;
    wrapIfNeeded();
    startLoop();
  };
  track.addEventListener("pointerup", endTouch);
  track.addEventListener("pointercancel", endTouch);

  track.addEventListener("scroll", () => {
    if (stepRafId !== null || rafId !== null) return;
    virtualX = track.scrollLeft;
    clearTimeout(scrollSettleTimer);
    scrollSettleTimer = setTimeout(() => {
      if (!isTouching && stepRafId === null) {
        wrapIfNeeded();
        startLoop();
      }
    }, 120);
  }, { passive: true });

  // закрытие активного видео на тач-устройствах при тапе вне карточки
  const onDocClick = (e) => {
    if (activeCard && !isHovering && !e.target.closest(".ig-card")) {
      deactivateCard(activeCard);
    }
  };
  document.addEventListener("click", onDocClick);

  const onKeyDown = (e) => {
    if (e.key === "Escape" && activeCard) deactivateCard(activeCard);
  };
  document.addEventListener("keydown", onKeyDown);

  // IntersectionObserver: ставим rAF на паузу вне экрана и лениво подготавливаем видео
  const sectionObserver = new IntersectionObserver((entries) => {
    isInView = entries[0]?.isIntersecting ?? true;
    if (isInView) startLoop();
    else {
      stopLoop();
      if (activeCard) deactivateCard(activeCard);
    }
  }, { rootMargin: "200px 0px" });
  sectionObserver.observe(section);

  const cardObserver = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;
      const v = entry.target.querySelector(".ig-video");
      if (v) ensureSrc(v);
      cardObserver.unobserve(entry.target);
    });
  }, { root: track, rootMargin: "0px 280px" });
  cards.forEach((card) => cardObserver.observe(card));

  const onVisibility = () => {
    if (document.hidden) {
      stopLoop();
      if (activeCard) deactivateCard(activeCard);
    } else {
      startLoop();
    }
  };
  document.addEventListener("visibilitychange", onVisibility);

  const resizeObserver = new ResizeObserver(() => syncLayout(false));
  resizeObserver.observe(track);

  syncLayout(true);
  startLoop();

  window.addEventListener("pagehide", () => {
    stopLoop();
    if (stepRafId !== null) cancelAnimationFrame(stepRafId);
    clearTimeout(scrollSettleTimer);
    sectionObserver.disconnect();
    cardObserver.disconnect();
    resizeObserver.disconnect();
    document.removeEventListener("click", onDocClick);
    document.removeEventListener("keydown", onKeyDown);
    document.removeEventListener("visibilitychange", onVisibility);
    cards.forEach((c) => deactivateCard(c));
  }, { once: true });
})();
