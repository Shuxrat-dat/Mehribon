# Архитектура, карта модулей, API

## 1. Выбор
Одно приложение **Next.js (App Router) + TypeScript**, PostgreSQL, Prisma, Zod, Tailwind, shadcn/ui, Recharts, Leaflet. Docker Compose: `app` и `db`, плюс ежедневный дамп.

Почему не отдельный NestJS: один клиент API (веб) и демо. Второй сервис добавил бы деплой, общие типы и двойную авторизацию без пользы. Бизнес-логика живёт в `src/modules/*` без зависимости от Next.js, поэтому выносится позже. Redis не нужен.

## 2. Слои

```mermaid
flowchart TD
  UI[Страницы и формы] --> H[REST /api/v1]
  UI --> S
  H --> G[Сессия, Zod]
  G --> S[Сервисы модулей: право и область]
  S --> DB[(PostgreSQL)]
  S --> P[Провайдеры: лицо, GPS, оплата, уведомления]
  CRON[Задачи по расписанию] --> S
```

Серверные страницы читают через те же сервисы, что и API; проверка прав находится в сервисах, а не в интерфейсе.

```
src/
  app/          страницы и /api/v1
  modules/      auth company hr attendance payroll inventory
                production distribution logistics partners
                finance reports notifications
  providers/    face/ gps/ payments/ notify/   (в демо симуляторы)
  lib/          db, money, time, i18n
  messages/     ru.json (uz.json позже)
prisma/         schema, migrations, seed
tests/
```

## 3. Ключевые решения
- **Остатки:** журнал `StockMovement` (только добавление) и `StockBalance` с `CHECK (quantity >= 0)`. Обе меняются в одной транзакции с блокировкой строки.
- **Повторное списание:** уникальный ключ идемпотентности на каждой проводке и проверка статуса документа в той же транзакции.
- **Деньги и количества:** `Decimal`, не `float`.
- **Время:** в БД UTC, показ Asia/Tashkent; у смены есть «рабочая дата».
- **Партии и цена:** количество списывается по FEFO, стоимость по средневзвешенной цене.
- **Сессии:** свои, в БД; cookie httpOnly, Secure, SameSite; пароли и PIN хешируются argon2id; ограничение попыток входа и PIN.
- **Права:** разрешение + область (компания, свой филиал, свои записи). Чужой объект отвечает 404.
- **CSRF:** проверка Origin на всех изменяющих запросах.
- **Файлы:** вне публичной папки, выдача после проверки прав; проверка типа и размера.
- **Биометрия:** отдельная таблица, шифрование ключом из окружения, срок хранения и удаление; в демо без шаблонов.
- **Демо-режим:** `DEMO_MODE=true` включает быстрый вход и сброс базы; при `false` этих маршрутов нет. Демо-сервер содержит только вымышленные данные.

## 4. Карта модулей

| Модуль | Отвечает за | Зависит от |
|---|---|---|
| auth | аккаунты, сессии, роли, аудит | — |
| company | филиалы, склады, отделы, настройки | auth |
| hr | сотрудники, документы, отпуска | company |
| attendance | графики, отметки, устройства | hr |
| inventory | номенклатура, партии, движения, инвентаризация, закупки | company |
| production | рецепты, план, выпуск, брак | inventory |
| distribution | заявки, накладные, приёмка, продажи филиалов | inventory |
| logistics | машины, рейсы, точки, GPS | distribution |
| partners | магазины, договоры, долги, реализация | logistics |
| payroll | схемы, ведомости, выплаты | attendance, distribution, production, logistics |
| finance | расходы, деньги, периоды, P&L | операционные модули |
| reports, notifications | отчёты, панель, уведомления | все |

## 5. REST API (`/api/v1`)

Списки: `?page&limit&sort&from&to&branchId&q`. Ошибки: `{ error: { code, message, fields? } }`. Смена статуса: `POST .../{id}/{action}`. «CRUD»: `GET /`, `POST /`, `GET /{id}`, `PATCH /{id}`, `DELETE /{id}` (мягкое удаление; проведённые документы не удаляются).

| Ресурс | Маршруты |
|---|---|
| auth | POST login, logout, password; GET me, sessions; DELETE sessions/{id} |
| users, roles | CRUD; users/{id}/block, unblock, reset-password; roles/{id}/permissions |
| audit | GET |
| employees | CRUD; {id}/account, dismiss, documents, history |
| departments, positions, branches, warehouses | CRUD; branches/{id}/summary; branches/compare |
| schedules, leave-requests | CRUD; leave-requests/{id}/approve, reject |
| attendance | GET; POST check-in, check-out; corrections, corrections/{id}/approve; devices/{id}/events |
| salary-structures, bonuses, advances, deductions | CRUD; {id}/approve |
| payroll-periods | CRUD; {id}/calculate, review, return, approve; {id}/records; records/{id}/payments, payslip |
| suppliers, items | CRUD; suppliers/{id}/payments |
| purchases | CRUD; {id}/receive |
| stock | GET balances, movements, lots |
| transfers | CRUD; {id}/ship, receive |
| writeoffs | CRUD; {id}/approve, reject |
| inventory-sessions | CRUD; {id}/count, approve |
| recipes | CRUD; {id}/versions |
| product-requests, production-plans, production-orders | CRUD; production-orders/{id}/start, complete |
| cash-shifts, sales, returns | open, close; POST sales, returns |
| vehicles, drivers, routes, trips | CRUD; trips/{id}/load, confirm-load, depart, return, close; stops/{id}/arrive, deliver, confirm, skip |
| gps | POST locations; GET vehicles/latest, trips/{id}/track |
| partners, contracts | CRUD; partners/{id}/debts, payments, counts, pin |
| expenses, cash-accounts, cash-transfers | CRUD; {id}/approve |
| periods | POST close, reopen |
| reports | GET reports/{name}?format=json,xlsx,pdf; dashboard |
| notifications | GET; POST {id}/read |
| demo | POST login-as, reset (только DEMO_MODE) |
