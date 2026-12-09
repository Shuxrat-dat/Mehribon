// Service worker курьера: показывает push о новом заказе, даже если сайт закрыт.
self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch {}
  event.waitUntil(
    self.registration.showNotification(data.title || "Yangi buyurtma", {
      body: data.body || "",
      icon: "/static/img/hero.webp",
      tag: "mehribon-order", // новое уведомление заменяет прежнее, а не копится
      renotify: true,
      vibrate: [200, 100, 200, 100, 300],
      data: { url: data.url || "/courier" },
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const url = event.notification.data?.url || "/courier";
  event.waitUntil(
    clients.matchAll({ type: "window", includeUncontrolled: true }).then((all) => {
      const open = all.find((client) => new URL(client.url).pathname.startsWith("/courier"));
      return open ? open.focus() : clients.openWindow(url);
    }),
  );
});
