# База данных (ERD)

Общие поля: `id`, `createdAt`, `updatedAt`, `createdById`. Справочники имеют `deletedAt` (мягкое удаление). Проведённые документы и движения не удаляются.

## Доступ и аудит
```mermaid
erDiagram
  Employee ||--o| User : "аккаунт"
  User ||--o{ UserRole : ""
  Role ||--o{ UserRole : ""
  Role ||--o{ RolePermission : ""
  Permission ||--o{ RolePermission : ""
  User ||--o{ UserSession : ""
  User ||--o{ AuditLog : ""
  User ||--o{ Notification : ""
```

## Персонал и зарплата
```mermaid
erDiagram
  Branch ||--o{ Employee : ""
  Department ||--o{ Employee : ""
  Position ||--o{ Employee : ""
  Employee ||--o{ Employee : "руководит"
  Employee ||--o{ EmploymentHistory : ""
  Employee ||--o{ EmployeeDocument : ""
  Employee ||--o{ EmployeeSchedule : ""
  Employee ||--o{ AttendanceRecord : ""
  AttendanceRecord ||--o{ AttendanceEvent : ""
  AttendanceRecord ||--o{ AttendanceCorrection : ""
  AttendanceDevice ||--o{ AttendanceEvent : ""
  Employee ||--o| BiometricProfile : ""
  Employee ||--o{ LeaveRequest : ""
  Employee ||--o{ SalaryStructure : "с датой действия"
  PayrollPeriod ||--o{ PayrollRecord : ""
  Employee ||--o{ PayrollRecord : ""
  PayrollRecord ||--o{ PayrollLine : ""
  PayrollRecord ||--o{ SalaryPayment : ""
  Employee ||--o{ Bonus : ""
  Employee ||--o{ Advance : ""
  Employee ||--o{ Deduction : ""
```

## Склад и производство
`Item` объединяет ингредиенты, полуфабрикаты, упаковку и торты (поле `type`): одно движение, одна инвентаризация и рецепты любой вложенности без дублирования таблиц. `Ingredients` и `Products` из задания это `Item` нужного типа.

```mermaid
erDiagram
  Branch ||--o| Warehouse : ""
  Warehouse ||--o{ StockBalance : ""
  Item ||--o{ StockLot : ""
  StockLot ||--o{ StockBalance : ""
  StockLot ||--o{ StockMovement : ""
  Warehouse ||--o{ StockMovement : ""
  Supplier ||--o{ Purchase : ""
  Purchase ||--o{ PurchaseItem : ""
  Purchase ||--o{ SupplierPayment : ""
  Item ||--o{ Recipe : "версии"
  Recipe ||--o{ RecipeItem : ""
  Item ||--o{ RecipeItem : "компонент"
  ProductRequest ||--o{ ProductRequestItem : ""
  ProductionPlan ||--o{ ProductionOrder : ""
  Recipe ||--o{ ProductionOrder : ""
  ProductionOrder ||--o{ ProductionBatch : ""
  ProductionBatch ||--o{ ProductionConsumption : "план и факт"
  ProductionBatch ||--o| StockLot : "готовая партия"
  Transfer ||--o{ TransferItem : ""
  WriteOff ||--o{ WriteOffItem : ""
  InventorySession ||--o{ InventoryItem : ""
```

## Продажи, логистика, партнёры, деньги
```mermaid
erDiagram
  Branch ||--o{ CashShift : ""
  CashShift ||--o{ Sale : ""
  Sale ||--o{ SaleItem : ""
  Sale ||--o{ SaleReturn : ""
  Vehicle ||--|| Warehouse : "склад машины"
  Employee ||--o| Driver : ""
  Vehicle ||--o{ Trip : ""
  Driver ||--o{ Trip : ""
  Route ||--o{ Trip : ""
  Trip ||--o{ TripStop : ""
  Trip ||--o{ GPSLocation : ""
  TripStop ||--o{ Delivery : ""
  PartnerStore ||--o{ Delivery : ""
  Delivery ||--o{ DeliveryItem : ""
  PartnerStore ||--o{ PartnerContract : ""
  PartnerStore ||--o| Warehouse : "реализация"
  PartnerStore ||--o{ ConsignmentCount : ""
  PartnerStore ||--o{ PartnerReturn : ""
  PartnerStore ||--o{ PartnerDebt : ""
  PartnerStore ||--o{ PartnerPayment : ""
  PartnerPayment ||--o{ PaymentAllocation : ""
  PartnerDebt ||--o{ PaymentAllocation : ""
  Branch ||--o{ Expense : ""
  Vehicle ||--o{ Expense : ""
  CashAccount ||--o{ CashMovement : ""
  Branch ||--o{ RevenueRecord : ""
```

Отдельно: `PeriodLock` (закрытые месяцы), `Setting` (коэффициенты, ставки, пороги).

## Ограничения и индексы

| Что | Правило |
|---|---|
| Остаток | `UNIQUE(warehouseId, itemId, lotId)`, `CHECK quantity >= 0` |
| Движение | `UNIQUE(idempotencyKey)`; индексы `(warehouseId, itemId, createdAt)`, `(documentType, documentId)` |
| Сотрудник | `UNIQUE(personnelNumber)`, индексы `branchId`, `status` |
| Аккаунт | `UNIQUE(login)`, `UNIQUE(employeeId)` |
| Посещаемость | `UNIQUE(employeeId, workDate, shiftId)` |
| Ведомость | `UNIQUE(periodId, employeeId)`; выплаты не больше суммы к выплате (проверка в транзакции) |
| Выручка | `UNIQUE(sourceType, sourceId)`, индекс `(date, branchId)` |
| Рейс | не больше одного активного на машину и на водителя (частичный уникальный индекс) |
| GPS | индекс `(tripId, recordedAt)` |
| Аудит | только добавление: кто, что, до, после, когда, откуда |
