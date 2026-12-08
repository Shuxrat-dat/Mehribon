"""Static mockup generator (stage 2). All products and prices here are DEMO data."""

from pathlib import Path

OUT = Path(__file__).parent

PHONE = "+998870878282"
PHONE_TEXT = "+998 87 087 82 82"
ADDRESS = "Pastdarg‘om tumani, Juma shahri"
HOURS = "11:00–23:00"
MAP_URL = "https://www.google.com/maps/search/?api=1&query=Juma+shahri+Pastdargom+tumani"

# (id, category, name, price in UZS, unit, description)
PRODUCTS = [
    (1, "DEMO Tortlar", "DEMO Tort 1", 120_000, "kg", "DEMO tavsif: tort tarkibi va ta’mi."),
    (2, "DEMO Tortlar", "DEMO Tort 2", 150_000, "kg", "DEMO tavsif: tort tarkibi va ta’mi."),
    (3, "DEMO Pirojniylar", "DEMO Pirojniy 1", 18_000, "dona", "DEMO tavsif."),
    (4, "DEMO Pirojniylar", "DEMO Pirojniy 2", 22_000, "dona", "DEMO tavsif."),
    (5, "DEMO Ichimliklar", "DEMO Ichimlik 1", 15_000, "dona", "DEMO tavsif."),
]

NAV = [("index.html", "Bosh sahifa"), ("menu.html", "Menyu"), ("contacts.html", "Aloqa")]


def money(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " so‘m"


def categories() -> dict[str, list[tuple]]:
    grouped: dict[str, list[tuple]] = {}
    for product in PRODUCTS:
        grouped.setdefault(product[1], []).append(product)
    return grouped


def anchor(name: str) -> str:
    return name.lower().replace(" ", "-")


def page(filename: str, title: str, body: str) -> None:
    links = "".join(
        f'<a href="{href}" class="nav-link"{" aria-current=page" if href == filename else ""}>'
        f"{label}</a>"
        for href, label in NAV
    )
    html = f"""<!doctype html>
<html lang="uz">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} | Mehribon Boutique Cafe</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<p class="demo-bar">Maket: mahsulotlar va narxlar DEMO</p>
<header class="wrap flex flex-wrap items-center justify-between gap-x-6 gap-y-2 py-4">
  <a href="index.html" class="font-display text-2xl text-gold">Mehribon</a>
  <nav class="flex gap-5 text-sm">{links}</nav>
</header>
<main>
{body}
</main>
<footer class="wrap mt-16 border-t border-line py-8 text-sm text-muted">
  <p>Mehribon Boutique Cafe, {ADDRESS}</p>
  <p>Har kuni {HOURS}. <a class="text-gold" href="tel:{PHONE}">{PHONE_TEXT}</a></p>
</footer>
</body>
</html>
"""
    (OUT / filename).write_text(html, encoding="utf-8", newline="\n")


def photo(label: str, css: str) -> str:
    return f'<div class="photo {css}" role="img" aria-label="{label}: DEMO rasm">DEMO rasm</div>'


def price_list(products: list[tuple]) -> str:
    rows = "".join(
        f"""<li><a class="row" href="product-{pid}.html">
  {photo(name, "size-16 shrink-0 rounded-full text-[0px]")}
  <span class="min-w-0 flex-1">
    <span class="flex items-baseline gap-2">
      <span class="font-display text-lg">{name}</span><span class="leader"></span>
    </span>
    <span class="block text-gold">{money(price)} <span class="text-muted">/ {unit}</span></span>
  </span>
</a></li>"""
        for pid, _, name, price, unit, _ in products
    )
    return f'<ul class="grid gap-x-12 md:grid-cols-2">{rows}</ul>'


def chips(cats: dict, base: str) -> str:
    return "".join(f'<a class="chip" href="{base}#{anchor(c)}">{c}</a>' for c in cats)


def build() -> None:
    cats = categories()

    page(
        "index.html",
        "Bosh sahifa",
        f"""<section class="hero">
  <div class="wrap grid items-center gap-8 py-10 md:grid-cols-2 md:py-20">
    <div>
      <h1 class="font-display text-4xl leading-tight text-balance md:text-6xl">
        Bayramingizga atab pishirilgan tortlar</h1>
      <p class="mt-4 max-w-md text-muted">Jumadagi qandolatxona va kafe. Tortga yozuv
        yozdiring, kunini va vaqtini tanlang.</p>
      <div class="mt-7 flex flex-wrap gap-3">
        <a class="btn" href="menu.html">Menyuni ko‘rish</a>
        <a class="btn-quiet" href="tel:{PHONE}">Qo‘ng‘iroq qilish</a>
      </div>
      <p class="mt-5 text-sm text-muted">Har kuni {HOURS} ochiq</p>
    </div>
    {photo("Tort", "mx-auto aspect-square w-full max-w-56 rounded-full md:max-w-sm")}
  </div>
</section>
<div class="scallop" aria-hidden="true"></div>
<section class="wrap py-10">
  <h2 class="section-title">Menyu</h2>
  <div class="mt-4 flex flex-wrap gap-2">{chips(cats, "menu.html")}</div>
  <div class="mt-6">{price_list(PRODUCTS[:4])}</div>
</section>""",
    )

    sections = "".join(
        f'<section id="{anchor(c)}" class="mt-10 scroll-mt-4"><h2 class="section-title">{c}</h2>'
        f'<div class="mt-3">{price_list(items)}</div></section>'
        for c, items in cats.items()
    )
    page(
        "menu.html",
        "Menyu",
        f"""<div class="wrap">
  <h1 class="font-display text-4xl">Menyu</h1>
  <div class="mt-4 flex flex-wrap gap-2">{chips(cats, "")}</div>
  {sections}
</div>""",
    )

    for pid, category, name, price, unit, description in PRODUCTS:
        note = "Og‘irligi 1 kg dan, 0,5 kg qadam bilan." if unit == "kg" else "Donalab sotiladi."
        page(
            f"product-{pid}.html",
            name,
            f"""<div class="wrap grid gap-8 md:grid-cols-2">
  {photo(name, "aspect-square w-full rounded-3xl")}
  <div>
    <a class="text-sm text-muted underline" href="menu.html#{anchor(category)}">{category}</a>
    <h1 class="mt-2 font-display text-4xl">{name}</h1>
    <p class="mt-3 text-2xl text-gold">{money(price)} <span class="text-muted">/ {unit}</span></p>
    <p class="mt-4 max-w-prose">{description}</p>
    <p class="mt-2 text-muted">{note} Buyurtma kamida 24 soat oldin qabul qilinadi.</p>
    <a class="btn mt-6 w-full md:w-auto" href="#bot" data-start="p_{pid}">Buyurtma berish</a>
    <p id="bot" class="bot-note">Bu maket: tayyor saytda tugma Telegram botni shu mahsulot
      bilan ochadi.</p>
    <p class="mt-3 text-sm text-muted">Yetkazib berish narxini operator aniqlaydi.</p>
  </div>
</div>""",
        )

    page(
        "contacts.html",
        "Aloqa",
        f"""<div class="wrap max-w-2xl">
  <h1 class="font-display text-4xl">Aloqa</h1>
  <dl class="mt-6 divide-y divide-line border-y border-line">
    <div class="py-4"><dt class="text-muted">Murojaat uchun</dt>
      <dd><a class="font-display text-2xl text-gold" href="tel:{PHONE}">{PHONE_TEXT}</a></dd></div>
    <div class="py-4"><dt class="text-muted">Manzil</dt><dd class="text-xl">{ADDRESS}</dd></div>
    <div class="py-4"><dt class="text-muted">Ish vaqti</dt>
      <dd class="text-xl">Har kuni {HOURS}</dd></div>
  </dl>
  <a class="btn mt-6" href="{MAP_URL}" target="_blank" rel="noopener">Xaritada ochish</a>
</div>""",
    )


if __name__ == "__main__":
    build()
