# Mehribon Boutique Cafe

Сайт с меню и Telegram-бот для заказов. Меню общее: изменили в админке, сразу видно на сайте
и в боте.

| Часть | Что делает |
|---|---|
| `web` | сайт и админка `/admin` |
| `bot` | заказы в Telegram (polling) |
| `db` | PostgreSQL 17 |
| `migrate` | обновляет структуру базы при запуске и сразу завершается |

Интерфейс клиента на узбекском (латиница), время Asia/Tashkent, цены в сумах целыми числами.

## Первый запуск на своём компьютере

Нужен только Docker (Docker Desktop на Windows).

### 1. Настройки

```powershell
Copy-Item .env.example .env
```

Заполните `.env`:

| Переменная | Что вписать |
|---|---|
| `POSTGRES_PASSWORD` | случайная строка **только из букв и цифр** |
| `DATABASE_URL` | тот же пароль вместо `PAROL` (нужен тестам; Docker подставляет адрес сам) |
| `SECRET_KEY` | случайная строка не короче 32 символов |
| `ADMIN_USERNAME` | логин админки |
| `ADMIN_PASSWORD_HASH` | см. шаг 2 |
| `COOKIE_SECURE` | `false` локально по http, `true` на сервере с HTTPS |
| `BOT_USERNAME`, `BOT_TOKEN`, `ADMIN_GROUP_ID`, `ADMIN_TG_IDS` | см. «Настройка бота» |

Случайную строку можно получить так (запустите дважды: для пароля и для ключа):

```powershell
docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_hex(32))"
```

### 2. Пароль админки

```powershell
docker compose build
```

```powershell
docker compose run --rm --no-deps web python -m app.admin.hash_password
```

Скопируйте всю напечатанную строку в `.env`. Одинарные кавычки нужны: в хеше есть знаки `$`.
Сам пароль нигде не хранится.

### 3. Запуск и демо-меню

```powershell
docker compose up -d --build
```

```powershell
docker compose run --rm web python -m app.seed
```

Сайт: http://127.0.0.1:8000, админка: http://127.0.0.1:8000/admin.

`app.seed` добавляет меню DEMO только в пустую базу, а фото только DEMO-товарам без фото.
Существующие названия, цены и фото он не меняет.

## Настройка бота

1. В Telegram откройте `@BotFather`, команда `/newbot`. Токен впишите в `BOT_TOKEN`,
   имя бота без `@` в `BOT_USERNAME`.
2. Создайте группу админов и добавьте в неё бота.
3. `ADMIN_TG_IDS`: числовые ID тех, кому можно принимать и отклонять заказы, через запятую.
4. `ADMIN_GROUP_ID`: ID группы (отрицательное число). Чтобы узнать ID группы и свой:
   остановите бота (`docker compose stop bot`), напишите в группе `/start@имя_бота`, откройте
   `https://api.telegram.org/bot<ТОКЕН>/getUpdates` и найдите `chat.id` и `from.id`.
5. Примените настройки: `docker compose up -d`.

Токен — это полный доступ к боту. Не пересылайте его. Если он куда-то попал или проект
передаётся заказчику, сделайте в `@BotFather` команду `/revoke` и впишите новый.

Запускайте только **одну** копию бота: две копии с одним токеном мешают друг другу.

## Ежедневная работа

- **Меню:** `/admin`. Товар можно скрыть галочкой «Faol», поднять на главную галочкой «Xit».
- **Фото:** JPEG, PNG или WebP до 5 МБ и 25 мегапикселей. Метаданные (в том числе геометка)
  удаляются.
- **Филиалы:** `/admin`, раздел «Filiallar»: адрес, телефон, часы и стоп-лист (чего сейчас нет
  в этом филиале). `python -m app.seed` добавляет второй, DEMO-филиал для показа выбора.
- **Заказы с сайта:** клиент собирает корзину и оформляет заказ без регистрации. Заказ приходит в
  ту же группу с пометкой «сайт» (до 10 секунд). Об ответе клиенту сообщают **по телефону**.
  С одного IP принимается не больше 10 попыток оформления в час.
- **Заказы:** приходят в группу, статус меняют кнопками «Принять» и «Отклонить». Решение
  принимается один раз. В админке заказы только для чтения.
- **Вход в админку:** после 5 неудачных попыток с одного IP вход закрыт на 15 минут.

Телефон, адрес, часы работы и правила заказа (за сколько часов, минимальный вес) заданы в
`app/business.py`. После изменения: `docker compose up -d --build`.

Правила заказа сейчас **демонстрационные**: не раньше чем за 24 часа, не дальше 30 дней, торт
от 1 кг с шагом 0,5 кг. Стоимость доставки называет оператор. Меню, цены и фото тоже DEMO
(источники фото: `assets/CREDITS.md`). Перед открытием для клиентов замените их.

```powershell
docker compose ps
```

```powershell
docker compose logs -f web bot
```

```powershell
docker compose down
```

`down` сохраняет данные. **Не добавляйте `-v`**: он удаляет базу и фото.

## Резервная копия

База:

```powershell
docker compose exec -T db pg_dump -U mehribon -Fc -f /tmp/db.dump mehribon
```

```powershell
docker compose cp db:/tmp/db.dump ./db.dump
```

Фото:

```powershell
docker compose cp web:/app/media ./media-backup
```

Храните копии не на том же сервере. В них есть телефоны и адреса клиентов, как и в базе.

Восстановление (**перезаписывает** текущие данные):

```powershell
docker compose stop web bot
```

```powershell
docker compose cp ./db.dump db:/tmp/restore.dump
```

```powershell
docker compose exec -T db pg_restore -U mehribon -d mehribon --clean --if-exists /tmp/restore.dump
```

```powershell
docker compose up -d
```

```powershell
docker compose cp ./media-backup/. web:/app/media
```

```powershell
docker compose exec -u root web chown -R app /app/media
```

## Деплой на VPS

Подойдёт Ubuntu 24.04 с 1–2 ГБ памяти. Нужен домен, у которого A-запись указывает на IP
сервера: без HTTPS админку открывать нельзя.

1. Установите Docker Engine с плагином Compose по
   [официальной инструкции](https://docs.docker.com/engine/install/ubuntu/) и Caddy по
   [инструкции Caddy](https://caddyserver.com/docs/install).
2. Откройте только SSH, HTTP и HTTPS:

   ```bash
   sudo ufw allow OpenSSH
   sudo ufw allow 80,443/tcp
   sudo ufw enable
   ```

3. Скопируйте на сервер в `/opt/mehribon`: `app`, `alembic`, `assets`, `alembic.ini`,
   `pyproject.toml`, `uv.lock`, `Dockerfile`, `.dockerignore`, `docker-compose.yml`,
   `.env.example`. Не копируйте свой локальный `.env`, `tools`, `.venv`.
4. На сервере создайте **новый** `.env` с новыми паролями, как в разделе «Первый запуск»
   (вместо `Copy-Item` — `cp`). Обязательно `COOKIE_SECURE=true`. Затем
   `chmod 600 .env`.
5. Остановите бота на своём компьютере (`docker compose stop bot`).
6. Запустите: `docker compose up -d --build`. Для демо-меню:
   `docker compose run --rm web python -m app.seed`.
7. Замените содержимое `/etc/caddy/Caddyfile` (подставьте свой домен):

   ```
   cafe.example.uz {
       request_body {
           max_size 6MB
       }
       reverse_proxy 127.0.0.1:8000
   }
   ```

   ```bash
   sudo systemctl reload caddy
   ```

   Сертификат HTTPS Caddy получит сам.
8. Проверьте: сайт открывается по `https://`, вход в `/admin` работает, тестовый заказ приходит
   в группу.

Порты сайта (8000) и базы (5433) открыты только на `127.0.0.1`, не меняйте это. Приложение
доверяет заголовкам прокси именно поэтому. Если вместо Caddy ставите другой прокси, он должен
**перезаписывать** `X-Forwarded-For`, а не дописывать к присланному клиентом, иначе защиту от
перебора пароля можно обойти.

После перезагрузки сервера всё поднимается само. Обновление: сделайте резервную копию,
скопируйте новые файлы и выполните `docker compose up -d --build`.

**Показать заказчику без VPS.** Бот работает через polling, поэтому ему не нужен домен, но
нужен постоянно запущенный процесс. На бесплатных хостингах, которые «засыпают» без
посетителей, бот перестанет отвечать. Для короткого показа проще запустить всё на своём
компьютере.

## Разработка и тесты

Нужны [uv](https://docs.astral.sh/uv/) и запущенная база.

```powershell
docker compose up -d db
```

```powershell
uv sync
```

```powershell
uv run ruff check .
```

```powershell
uv run pytest
```

Тесты создают отдельную базу `mehribon_test` и пересоздают её при каждом запуске. Рабочую базу
они не трогают. Telegram в тестах заменён заглушкой.

Что покрыто: оформление заказа целиком, двойное подтверждение, «Назад» и «Отмена», чужой
контакт, права на смену статуса, однократность решения, повторная отправка в группу, карточки
и листание в боте, загрузка фото, защита админки, страницы сайта.

Стили собираются [Tailwind CLI](https://tailwindcss.com/blog/standalone-cli) (v4) после правки
шаблонов; готовый `style.css` лежит в проекте:

```powershell
.\tools\tailwindcss.exe -i app\web\static\input.css -o app\web\static\style.css --minify
```

## Ограничения MVP

- Корзина и незаконченный диалог в боте хранятся в памяти: после перезапуска клиент начинает
  заново. Оформленные заказы в базе не теряются.
- Онлайн-оплаты нет: оплата при получении.
- Телефон в заказах с сайта не подтверждается SMS: перед выполнением позвоните клиенту.
- Старые файлы фото после замены остаются на диске.
- Счётчик попыток входа сбрасывается при перезапуске `web`.
