// Выбор точки доставки. Без карты заказ всё равно можно оформить.
(() => {
  const box = document.getElementById("map-box");
  if (!box || !window.L) return;
  const form = box.closest("form");
  const { lat, lon } = form.elements;
  const output = document.getElementById("quote");
  let map, marker;

  const branch = () => form.querySelector('[name="branch_id"]:checked');
  const center = () => {
    const data = (branch() || form.querySelector('[name="branch_id"]')).dataset;
    return [Number(data.lat) || 39.716, Number(data.lon) || 66.664];
  };

  async function quote() {
    if (!lat.value || !branch()) return;
    const body = new URLSearchParams({ branch_id: branch().value, lat: lat.value, lon: lon.value });
    try {
      const response = await fetch("/delivery/quote", { method: "POST", body });
      output.textContent = (await response.json()).text;
    } catch {
      output.textContent = "";
    }
  }

  function pick(point) {
    lat.value = point.lat.toFixed(6);
    lon.value = point.lng.toFixed(6);
    if (marker) marker.setLatLng(point);
    else marker = L.circleMarker(point, { radius: 10, color: "#ffffff", fillColor: "#a4161a", fillOpacity: 1 }).addTo(map);
    quote();
  }

  function show() {
    box.hidden = form.elements.delivery_type.value !== "delivery";
    if (box.hidden) return;
    if (!map) {
      map = L.map("map").setView(center(), 13);
      L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
        maxZoom: 19,
        attribution: "&copy; OpenStreetMap",
        // OSM требует Referer, а сайт по умолчанию отдаёт его только своим страницам
        referrerPolicy: "strict-origin-when-cross-origin",
      }).addTo(map);
      map.on("click", (event) => pick(event.latlng));
      if (lat.value) pick(L.latLng(Number(lat.value), Number(lon.value)));
    }
    map.invalidateSize();
  }

  document.getElementById("locate").addEventListener("click", () => {
    navigator.geolocation?.getCurrentPosition(
      ({ coords }) => {
        const point = L.latLng(coords.latitude, coords.longitude);
        map.setView(point, 15);
        pick(point);
      },
      () => { output.textContent = "Joylashuv aniqlanmadi, xaritada belgilang."; },
    );
  });
  form.addEventListener("change", (event) => {
    if (event.target.name === "delivery_type") show();
    if (event.target.name === "branch_id") quote();
  });
  document.addEventListener("mehribon:cart-updated", quote);
  show();
})();
