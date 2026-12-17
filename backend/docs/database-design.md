# AutoParts Pro — MySQL Database Design (Phase B2 — Revised)

> **Status**: Design & Review Checkpoint (No SQLAlchemy models, migrations, or production tables created yet.)  
> **Target Engine**: **MySQL 8.0.16+** (`InnoDB`, `utf8mb4`, `utf8mb4_unicode_ci`)

---

## 1. Existing Frontend Entity Inventory

Inspected from [src/types/index.ts](../../src/types/index.ts), [src/services/index.ts](../../src/services/index.ts), [src/services/reporting.ts](../../src/services/reporting.ts), [src/mock/data.ts](../../src/mock/data.ts), and [src/App.tsx](../../src/App.tsx):

| # | Frontend Entity | Storage Location | Purpose |
|---|---|---|---|
| 1 | `Store.shop` | `localStorage['autoparts-pro-v2']` | Store brand name displayed on receipts, reports, and sidebar |
| 2 | `Store.staff` + `Role` | `Store.staff[]` + runtime `role` state | Staff accounts (`name`, `role`: `'Admin / Owner' \| 'Billing Staff' \| 'Viewer'`, `active`) |
| 3 | `Product` | `Store.products[]` | Spare parts catalogue, vehicle fitment metadata, pricing, stock, rack, barcode/SKU |
| 4 | `Contact` (Customers) | `Store.customers[]` | Customer directory & credit receivable `balance` |
| 5 | `Contact` (Suppliers) | `Store.suppliers[]` | Supplier directory & payable `balance` |
| 6 | `Invoice` | `Store.invoices[]` | POS sales invoices with embedded `items[]`, discount, 18% GST tax, payment, `returned` flag |
| 7 | `Purchase` | `Store.purchases[]` | Stock inward purchases from suppliers |
| 8 | `Movement` | `Store.movements[]` | Mixed log: actual stock changes (`quantity != 0`) AND non-stock events (`quantity == 0` for settlements and six-month archive actions) |
| 9 | `SixMonthArchive` | `Store.archives[]` | Immutable six-month (`H1`/`H2`) reconciliation & export snapshots |

---

## 2. Proposed Table Summary (15 Tables)

| # | Table | Category | Purpose |
|---|---|---|---|
| 1 | `shops` | Core / Settings | Business profile (`Store.shop`) and future-ready tenant boundary |
| 2 | `users` | Auth / Identity | Login credentials (`username`, `email`, `password_hash`, `full_name`) |
| 3 | `shop_staff` | RBAC / Membership | Maps `Store.staff` (`name`, `role`, `active`) to `shops` and `users` |
| 4 | `products` | Catalogue | Spare parts, pricing, stock, thresholds, vehicle fitment, `barcode`, `sku` |
| 5 | `customers` | Contacts | Customer directory and credit balance |
| 6 | `suppliers` | Contacts | Supplier directory and payable balance |
| 7 | `invoices` | Sales / POS | Invoice header, customer snapshot, financial totals, payment, return status |
| 8 | `invoice_items` | Sales / POS | Normalized sold line items with price/name/SKU snapshots |
| 9 | `invoice_returns` | Returns | Return header(s) per invoice (supports full and future partial returns) |
| 10 | `invoice_return_items` | Returns | Normalized returned line items and quantities |
| 11 | `purchases` | Procurement | Supplier purchase header |
| 12 | `purchase_items` | Procurement | Normalized purchase line items |
| 13 | `stock_movements` | Inventory | **Exclusively** actual inventory quantity changes (`quantity <> 0`, `product_id NOT NULL`) |
| 14 | `audit_logs` | Audit / Activity | Staff actions, settlements, archive events, settings/product administrative events |
| 15 | `six_month_archives` | Reporting | Immutable six-month (`H1`/`H2`) snapshot records |

---

## 3. Revised MySQL ER Diagram

```mermaid
erDiagram
    shops ||--o{ shop_staff : has_staff
    users ||--o{ shop_staff : holds_membership
    shops ||--o{ products : stocks
    shops ||--o{ customers : serves
    shops ||--o{ suppliers : buys_from
    shops ||--o{ invoices : issues
    shops ||--o{ purchases : records
    shops ||--o{ stock_movements : tracks_stock
    shops ||--o{ audit_logs : logs_activity
    shops ||--o{ six_month_archives : archives

    customers ||--o{ invoices : billed_on
    users ||--o{ invoices : created_by
    invoices ||--|{ invoice_items : contains
    products ||--o{ invoice_items : sold_in

    invoices ||--o{ invoice_returns : has_returns
    users ||--o{ invoice_returns : processed_by
    invoice_returns ||--|{ invoice_return_items : restores
    invoice_items ||--o{ invoice_return_items : references
    products ||--o{ invoice_return_items : restocked_by

    suppliers ||--o{ purchases : supplies
    users ||--o{ purchases : recorded_by
    purchases ||--|{ purchase_items : contains
    products ||--o{ purchase_items : purchased_in

    products ||--o{ stock_movements : inventory_delta
    users ||--o{ stock_movements : performed_by
    users ||--o{ audit_logs : actor
    users ||--o{ six_month_archives : archived_by
```

---

## 4. Complete Column Definitions & Data Types

All tables use `ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci`.

### 4.1 `shops`
| Column | Type | Null | Constraints / Notes |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED` | NO | `PK, AUTO_INCREMENT` |
| `name` | `VARCHAR(150)` | NO | Maps to `Store.shop` |
| `gstin` | `VARCHAR(20)` | YES | `NULL` (optional store GSTIN) |
| `address` | `VARCHAR(255)` | YES | `NULL` |
| `phone` | `VARCHAR(30)` | YES | `NULL` |
| `created_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3)` |
| `updated_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)` |

### 4.2 `users`
| Column | Type | Null | Constraints / Notes |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED` | NO | `PK, AUTO_INCREMENT` |
| `full_name` | `VARCHAR(120)` | NO | |
| `username` | `VARCHAR(80)` | YES | `UNIQUE (username)` |
| `email` | `VARCHAR(150)` | YES | `UNIQUE (email)` |
| `password_hash` | `VARCHAR(255)` | YES | `NULL` only for unactivated legacy staff until credentials are set |
| `is_active` | `TINYINT(1)` | NO | `DEFAULT 1` |
| `created_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3)` |
| `updated_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)` |

### 4.3 `shop_staff`
Maps `Store.staff` (`name`, `role`, `active`) to `shops` and `users`.

| Column | Type | Null | Constraints / Notes |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED` | NO | `PK, AUTO_INCREMENT` |
| `shop_id` | `BIGINT UNSIGNED` | NO | `FK -> shops.id` (`ON DELETE RESTRICT`) |
| `user_id` | `BIGINT UNSIGNED` | YES | `FK -> users.id` (`ON DELETE SET NULL`), `UNIQUE (shop_id, user_id)` |
| `display_name` | `VARCHAR(120)` | NO | Maps to `Store.staff[].name` |
| `role` | `ENUM('Admin / Owner', 'Billing Staff', 'Viewer')` | NO | Maps to `Store.staff[].role` |
| `is_active` | `TINYINT(1)` | NO | `DEFAULT 1`, maps to `Store.staff[].active` |
| `created_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3)` |
| `updated_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)` |

### 4.4 `products`
| Column | Type | Null | Constraints / Notes |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED` | NO | `PK, AUTO_INCREMENT` |
| `shop_id` | `BIGINT UNSIGNED` | NO | `FK -> shops.id` (`ON DELETE RESTRICT`) |
| `legacy_id` | `VARCHAR(64)` | YES | `UNIQUE (shop_id, legacy_id)` (`PRD-...`) |
| `name` | `VARCHAR(200)` | NO | Required |
| `sku` | `VARCHAR(80)` | NO | `INDEX (shop_id, sku)` (non-unique initially; see Section 6) |
| `barcode` | `VARCHAR(80)` | NO | `UNIQUE (shop_id, barcode)` (matches `saveProduct` validation) |
| `brand` | `VARCHAR(100)` | NO | `DEFAULT ''` |
| `category` | `VARCHAR(100)` | NO | `DEFAULT ''` |
| `vehicle_make` | `VARCHAR(100)` | NO | `DEFAULT ''` (`Product.manufacturer`) |
| `vehicle_model` | `VARCHAR(100)` | NO | `DEFAULT ''` (`Product.model`) |
| `vehicle_year` | `VARCHAR(40)` | NO | `DEFAULT ''` (`Product.year`) |
| `vehicle_variant` | `VARCHAR(100)` | NO | `DEFAULT ''` (`Product.variant`) |
| `part_number` | `VARCHAR(100)` | NO | `DEFAULT ''` (`Product.part`) |
| `cost_price` | `DECIMAL(12, 2)` | NO | `DEFAULT 0.00`, `CHECK (cost_price >= 0)` |
| `selling_price` | `DECIMAL(12, 2)` | NO | `DEFAULT 0.00`, `CHECK (selling_price >= 0)` |
| `stock` | `INT` | NO | `DEFAULT 0`, `CHECK (stock >= 0)` |
| `min_stock` | `INT` | NO | `DEFAULT 0`, `CHECK (min_stock >= 0)` |
| `rack_location` | `VARCHAR(60)` | NO | `DEFAULT ''` |
| `description` | `TEXT` | YES | `NULL` |
| `image_url` | `TEXT` | YES | `NULL` |
| `is_active` | `TINYINT(1)` | NO | `DEFAULT 1` |
| `created_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3)` |
| `updated_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)` |

### 4.5 `customers` & `suppliers` (separate tables, identical columns)
| Column | Type | Null | Constraints / Notes |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED` | NO | `PK, AUTO_INCREMENT` |
| `shop_id` | `BIGINT UNSIGNED` | NO | `FK -> shops.id` (`ON DELETE RESTRICT`) |
| `legacy_id` | `VARCHAR(64)` | YES | `UNIQUE (shop_id, legacy_id)` (`CON-...`) |
| `name` | `VARCHAR(150)` | NO | `INDEX (shop_id, name)` |
| `phone` | `VARCHAR(30)` | NO | `DEFAULT ''` |
| `email` | `VARCHAR(150)` | NO | `DEFAULT ''` |
| `address` | `VARCHAR(255)` | NO | `DEFAULT ''` |
| `gstin` | `VARCHAR(20)` | NO | `DEFAULT ''` |
| `balance` | `DECIMAL(12, 2)` | NO | `DEFAULT 0.00`, `CHECK (balance >= 0)` |
| `created_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3)` |
| `updated_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)` |

### 4.6 `invoices`
| Column | Type | Null | Constraints / Notes |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED` | NO | `PK, AUTO_INCREMENT` |
| `shop_id` | `BIGINT UNSIGNED` | NO | `FK -> shops.id` (`ON DELETE RESTRICT`) |
| `legacy_id` | `VARCHAR(64)` | YES | `UNIQUE (shop_id, legacy_id)` |
| `invoice_number` | `VARCHAR(64)` | NO | `UNIQUE (shop_id, invoice_number)` (`INV-...`) |
| `customer_id` | `BIGINT UNSIGNED` | YES | `FK -> customers.id` (`ON DELETE SET NULL`) |
| `customer_name` | `VARCHAR(150)` | NO | `DEFAULT 'Walk-in Customer'` (historical snapshot) |
| `customer_phone` | `VARCHAR(30)` | NO | `DEFAULT ''` (historical snapshot) |
| `issued_at` | `DATETIME(3)` | NO | `INDEX (shop_id, issued_at)` |
| `subtotal` | `DECIMAL(12, 2)` | NO | `CHECK (subtotal >= 0)` |
| `discount_amount` | `DECIMAL(12, 2)` | NO | `DEFAULT 0.00`, `CHECK (discount_amount >= 0)` |
| `tax_amount` | `DECIMAL(12, 2)` | NO | `DEFAULT 0.00`, `CHECK (tax_amount >= 0)` |
| `total_amount` | `DECIMAL(12, 2)` | NO | `CHECK (total_amount >= 0)` |
| `paid_amount` | `DECIMAL(12, 2)` | NO | `DEFAULT 0.00`, `CHECK (paid_amount >= 0 AND paid_amount <= total_amount)` |
| `payment_method` | `VARCHAR(30)` | NO | `DEFAULT 'Cash'` |
| `return_status` | `ENUM('none', 'partial', 'full')` | NO | `DEFAULT 'none'` (`is_returned` equivalent: `'full'` maps to `returned: true`) |
| `created_by_user_id` | `BIGINT UNSIGNED` | YES | `FK -> users.id` (`ON DELETE SET NULL`) |
| `created_at` | `DATETIME(3)` | NO | `CURRENT_TIMESTAMP(3)` |

### 4.7 `invoice_items`
| Column | Type | Null | Constraints / Notes |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED` | NO | `PK, AUTO_INCREMENT` |
| `invoice_id` | `BIGINT UNSIGNED` | NO | `FK -> invoices.id` (`ON DELETE CASCADE`) |
| `product_id` | `BIGINT UNSIGNED` | NO | `FK -> products.id` (`ON DELETE RESTRICT`) |
| `product_name_snapshot` | `VARCHAR(200)` | NO | Preserves product name at sale time |
| `sku_snapshot` | `VARCHAR(80)` | NO | Preserves SKU at sale time |
| `unit_price` | `DECIMAL(12, 2)` | NO | `CHECK (unit_price >= 0)` |
| `quantity` | `INT` | NO | `CHECK (quantity > 0)` |
| `line_total` | `DECIMAL(12, 2)` | NO | `CHECK (line_total >= 0)` |

### 4.8 `invoice_returns` & `invoice_return_items`
Supports multiple return records per invoice (for future partial returns) while preserving current full-return behavior.

- **`invoice_returns`**:
  - `id` (`BIGINT UNSIGNED PK AUTO_INCREMENT`)
  - `shop_id` (`FK -> shops.id`, `ON DELETE RESTRICT`)
  - `invoice_id` (`FK -> invoices.id`, `ON DELETE RESTRICT`, `INDEX (shop_id, invoice_id)` — **not unique**, allowing 1:N)
  - `return_type` (`ENUM('full', 'partial')`, `DEFAULT 'full'`)
  - `processed_by_user_id` (`FK -> users.id`, `ON DELETE SET NULL`)
  - `refund_amount` (`DECIMAL(12, 2)`, `CHECK (refund_amount >= 0)`)
  - `balance_adjusted` (`DECIMAL(12, 2)`, `DEFAULT 0.00`, `CHECK (balance_adjusted >= 0)`)
  - `returned_at` (`DATETIME(3)`)
  - `notes` (`VARCHAR(255)`, `NULL`)
- **`invoice_return_items`**:
  - `id` (`BIGINT UNSIGNED PK AUTO_INCREMENT`)
  - `return_id` (`FK -> invoice_returns.id`, `ON DELETE CASCADE`)
  - `invoice_item_id` (`FK -> invoice_items.id`, `ON DELETE RESTRICT`)
  - `product_id` (`FK -> products.id`, `ON DELETE RESTRICT`)
  - `quantity` (`INT`, `CHECK (quantity > 0)`)
  - `refund_amount` (`DECIMAL(12, 2)`, `CHECK (refund_amount >= 0)`)

### 4.9 `purchases` & `purchase_items`
- **`purchases`**: `id`, `shop_id` (`FK -> shops.id`), `legacy_id` (`UNIQUE (shop_id, legacy_id)`), `purchase_number` (`UNIQUE (shop_id, purchase_number)`), `supplier_id` (`FK -> suppliers.id`, `ON DELETE SET NULL`), `supplier_name` (`VARCHAR(150)` snapshot), `purchased_at` (`DATETIME(3)`), `total_amount` (`DECIMAL(12, 2)`, `CHECK >= 0`), `created_by_user_id` (`FK -> users.id`, `ON DELETE SET NULL`), `created_at` (`DATETIME(3)`).
- **`purchase_items`**: `id`, `purchase_id` (`FK -> purchases.id`, `ON DELETE CASCADE`), `product_id` (`FK -> products.id`, `ON DELETE RESTRICT`), `product_name_snapshot` (`VARCHAR(200)`), `unit_cost` (`DECIMAL(12, 2)`, `CHECK >= 0`), `quantity` (`INT`, `CHECK > 0`), `line_total` (`DECIMAL(12, 2)`, `CHECK >= 0`).

### 4.10 `stock_movements` (Exclusively Inventory Quantity Changes)
| Column | Type | Null | Constraints / Notes |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED` | NO | `PK, AUTO_INCREMENT` |
| `shop_id` | `BIGINT UNSIGNED` | NO | `FK -> shops.id` (`ON DELETE RESTRICT`) |
| `legacy_id` | `VARCHAR(64)` | YES | `UNIQUE (shop_id, legacy_id)` |
| `movement_code` | `VARCHAR(64)` | NO | `UNIQUE (shop_id, movement_code)` |
| `product_id` | `BIGINT UNSIGNED` | NO | `FK -> products.id` (`ON DELETE RESTRICT`) — always linked to a product |
| `product_name_snapshot` | `VARCHAR(200)` | NO | |
| `quantity` | `INT` | NO | **`CHECK (quantity <> 0)`** — never stores `0` |
| `movement_kind` | `ENUM('purchase','return','restock','sale','adjustment_in','adjustment_out','initial')` | NO | |
| `reason` | `VARCHAR(255)` | NO | |
| `reference_type` | `VARCHAR(40)` | YES | `'invoice'`, `'purchase'`, `'return'`, `'manual'` |
| `reference_id` | `BIGINT UNSIGNED` | YES | |
| `user_id` | `BIGINT UNSIGNED` | YES | `FK -> users.id` (`ON DELETE SET NULL`) |
| `actor_role` | `VARCHAR(40)` | NO | |
| `occurred_at` | `DATETIME(3)` | NO | `INDEX (shop_id, occurred_at)`, `INDEX (shop_id, product_id, occurred_at)` |

### 4.11 `audit_logs` (Non-Stock Administrative, Financial & System Activity)
| Column | Type | Null | Constraints / Notes |
|---|---|---|---|
| `id` | `BIGINT UNSIGNED` | NO | `PK, AUTO_INCREMENT` |
| `shop_id` | `BIGINT UNSIGNED` | NO | `FK -> shops.id` (`ON DELETE RESTRICT`) |
| `legacy_id` | `VARCHAR(64)` | YES | `UNIQUE (shop_id, legacy_id)` (for migrated `quantity = 0` `Movement` rows) |
| `event_type` | `VARCHAR(60)` | NO | e.g. `'customer_settlement'`, `'supplier_settlement'`, `'period_archived'`, `'product_deactivated'`, `'shop_updated'`, `'staff_updated'` |
| `entity_type` | `VARCHAR(40)` | NO | `'customer'`, `'supplier'`, `'archive'`, `'product'`, `'shop'`, `'staff'` |
| `entity_id` | `BIGINT UNSIGNED` | YES | |
| `entity_label` | `VARCHAR(200)` | NO | e.g. contact name or period label |
| `summary` | `VARCHAR(255)` | NO | Human-readable message shown in Activity Logs |
| `details_json` | `JSON` | YES | Structured metadata (e.g. settled amount) |
| `user_id` | `BIGINT UNSIGNED` | YES | `FK -> users.id` (`ON DELETE SET NULL`) |
| `actor_role` | `VARCHAR(40)` | NO | |
| `occurred_at` | `DATETIME(3)` | NO | `INDEX (shop_id, occurred_at)` |

> **Preserving Activity Logs**: The backend Activity Logs endpoint/service will query a unified timeline combining `stock_movements` and `audit_logs` ordered by `occurred_at DESC`, preserving every existing Activity Log entry and summary metric without polluting `stock_movements` with `quantity = 0` rows.

### 4.12 `six_month_archives`
`id`, `shop_id` (`FK -> shops.id`), `legacy_id` (`UNIQUE (shop_id, legacy_id)`), `archive_code` (`UNIQUE (shop_id, archive_code)`), `period_key` (`UNIQUE (shop_id, period_key)`), `period_label`, `start_date`, `end_date`, `archived_at`, `archived_by_user_id` (`FK -> users.id`, `ON DELETE SET NULL`), `archived_by_role`, `pdf_initiated_at`, `backup_initiated_at`, `notes`, `record_counts_json` (`JSON`), `totals_json` (`JSON`), `invoice_ids_json` (`JSON`), `purchase_ids_json` (`JSON`), `movement_ids_json` (`JSON`), `product_snapshot_json` (`JSON`).

---

## 5. Staff & Role Architecture

- **Frontend Mapping**:
  - `Store.staff[]` (`{ name, role, active }`) maps to `shop_staff` (`display_name`, `role`, `is_active`).
  - `Role` (`'Admin / Owner'`, `'Billing Staff'`, `'Viewer'`) maps to `shop_staff.role`.
- **Independent Preservation of `Store.staff` (No Placeholder Users)**:
  - `shop_staff.user_id` is **nullable (`NULL`)** for staff members who do not yet have login credentials.
  - Migrating `Store.staff[]` inserts rows directly into `shop_staff` with `user_id = NULL`, `display_name`, `role`, and `is_active`.
  - **No placeholder `users` rows or dummy passwords** are ever created. A `shop_staff` row with `user_id IS NULL` cannot log in until linked to a real user account.
- **Phase B3 Authentication & Account Linking Flow**:
  1. During initial setup (or Admin onboarding), the shop owner creates a real `users` account (`username`/`email` + hashed password) and links it to an existing `Admin / Owner` row in `shop_staff` by setting `shop_staff.user_id = users.id` (or creating a new `shop_staff` row).
  2. An `Admin / Owner` can later provision/invite any unlinked `shop_staff` member by creating their `users` record and setting `shop_staff.user_id = users.id` without duplicating the staff record or losing their existing `display_name` and `role`.
  3. Because `UNIQUE (shop_id, user_id)` permits multiple `NULL` values in MySQL, any number of unlinked staff records can coexist cleanly in `shop_staff`.
- **Backend RBAC Enforcement**:
  - Authenticated requests resolve `(user_id, shop_id)` → `shop_staff` and verify `users.is_active = 1` AND `shop_staff.is_active = 1` AND `shop_staff.role` server-side, independent of frontend UI state:
    - `Admin / Owner`: Full access (products, stock adjustments, purchases, returns, settlements, staff, settings, archives).
    - `Billing Staff`: POS billing (`completeInvoice`), customer creation/view, read access to catalogue/invoices.
    - `Viewer`: Read-only access across permitted views; all mutating endpoints return `403 Forbidden`.

---

## 6. SKU, Barcode, Historical Protection & Tenant Isolation Integrity

- **Multi-Tenant Composite Foreign-Key Isolation (Phase B2.1)**:
  - **Direct `shop_id` Ownership on Line Items**: `invoice_items`, `purchase_items`, and `invoice_return_items` all carry `shop_id BIGINT UNSIGNED NOT NULL` (`FK -> shops.id ON DELETE RESTRICT`), matching their parent headers.
  - **Composite Unique Targets**: `products`, `customers`, `suppliers`, `invoices`, `invoice_items` (`(shop_id, id)` and `(shop_id, invoice_id, id)`), `invoice_returns` (`(shop_id, id)` and `(shop_id, invoice_id, id)`), and `purchases` each define composite unique targets.
  - **Composite Tenant-Scoped Foreign Keys (`ON DELETE RESTRICT`)**:
    - `invoices(shop_id, customer_id) -> customers(shop_id, id)` (`customer_id` remains nullable for walk-in customers; MySQL/SQLite `MATCH SIMPLE` allows `customer_id = NULL` while rejecting any non-null cross-shop `customer_id`)
    - `invoice_items(shop_id, invoice_id) -> invoices(shop_id, id)` and `(shop_id, product_id) -> products(shop_id, id)`
    - `invoice_returns(shop_id, invoice_id) -> invoices(shop_id, id)`
    - `invoice_return_items(shop_id, invoice_id, return_id) -> invoice_returns(shop_id, invoice_id, id)`, `(shop_id, invoice_id, invoice_item_id) -> invoice_items(shop_id, invoice_id, id)`, and `(shop_id, product_id) -> products(shop_id, id)` (prevents both cross-shop AND same-shop cross-invoice return mismatches)
    - `purchases(shop_id, supplier_id) -> suppliers(shop_id, id)` (`supplier_id` remains nullable for unlinked historical purchases)
    - `purchase_items(shop_id, purchase_id) -> purchases(shop_id, id)` and `(shop_id, product_id) -> products(shop_id, id)`
    - `stock_movements(shop_id, product_id) -> products(shop_id, id)`
  - **ORM Delete Safety**: `Invoice.items`, `Purchase.items`, and `InvoiceReturn.items` use `passive_deletes="all"` with no `delete`/`delete-orphan` cascade, so ORM deletes hit `ON DELETE RESTRICT` directly without attempting to nullify child FKs.
  - **Guarantees & Limitations**: Cross-shop entity references are rejected at the database level for all normalized FKs. Polymorphic reference IDs (`audit_logs.entity_id`, `stock_movements.reference_id`) have no DB FK and must continue to be scoped by `shop_id` in application queries.
- **Barcode Uniqueness**: `saveProduct` in [src/App.tsx](../../src/App.tsx) already rejects duplicate barcodes (`p.barcode.trim() === draft.barcode.trim() && p.id !== draft.id`). Therefore, `UNIQUE (shop_id, barcode)` is enforced at the database level.
- **SKU Non-Uniqueness in Legacy Data**: `saveProduct` does **not** validate `sku` uniqueness. Enforcing `UNIQUE (shop_id, sku)` immediately would fail migration on shops with duplicate SKUs.
  - **Phase B2/Migration Plan**: Create `INDEX (shop_id, sku)` (non-unique) initially. During `localStorage` import, detect any duplicate SKUs and emit a **SKU Conflict Report** for admin cleanup. Only after conflicts are resolved (and if approved) will a future migration add `UNIQUE (shop_id, sku)`.
- **Historical Record Protection**:
  - **Preventing Product Deletion**: `invoice_items.product_id`, `purchase_items.product_id`, `invoice_return_items.product_id`, and `stock_movements.product_id` all use `ON DELETE RESTRICT`. A product referenced by any sale, purchase, return, or stock movement cannot be hard-deleted.
  - **Deactivation & Archival Behavior**:
    - Products are soft-deactivated (`products.is_active = 0`, matching `"Deactivate Part"`), hiding them from active POS barcode/SKU lookup (`barcodeService.find`) while keeping all historical invoices, purchases, and reports intact.
    - Staff are soft-deactivated (`shop_staff.is_active = 0`), revoking access while preserving historical `users` / `audit_logs` attribution.
    - Six-month archives (`six_month_archives`) are immutable point-in-time snapshots; archiving a period **never** deletes or alters live `invoices`, `purchases`, `stock_movements`, or `products`.
  - **Customer & Supplier Snapshots**: `invoices.customer_name`, `invoices.customer_phone`, `purchases.supplier_name`, `invoice_items.product_name_snapshot`, `invoice_items.sku_snapshot`, and `purchase_items.product_name_snapshot` store point-in-time values even if a contact or product is later edited or `customer_id`/`supplier_id` is `NULL`.
  - **Traceable Audit & Stock History**: `stock_movements` and `audit_logs` are append-only (`ON DELETE SET NULL` on `user_id` with `actor_role` preserved) so historical traceability is never broken.
- **Returns Cumulative Guard**: Inside a `SELECT ... FOR UPDATE` transaction, before inserting `invoice_return_items`, verify for each line:
  `COALESCE(SUM(existing_return_items.quantity), 0) + new_return_qty <= invoice_item.quantity`
  and `COALESCE(SUM(existing_returns.refund_amount), 0) + new_refund <= invoice.total_amount`.
  When cumulative returned quantity equals total sold quantity across all items, `invoices.return_status` transitions to `'full'`; otherwise `'partial'`.

---

## 7. Financial Integrity & Precision

- **Monetary Columns**: All money columns use `DECIMAL(12, 2)` — never `FLOAT` or `DOUBLE`.
- **No Float Arithmetic in Python**:
  - All incoming monetary inputs and percentages are parsed via `Decimal(str(value))` (never `Decimal(float_val)` or binary `float`).
  - Intermediate calculations stay in `decimal.Decimal` and currency values are quantized to `Decimal('0.01')` using `ROUND_HALF_UP`.
- **Exact GST & Invoice Parity (`billingService.calculate`)**:
  - Frontend formula in [src/services/index.ts](../../src/services/index.ts):
    - `subtotal = items.reduce((sum, i) => sum + i.product.price * i.qty, 0)`
    - `reduction = (subtotal * Math.min(100, Math.max(0, discount))) / 100`
    - `tax = Math.round((subtotal - reduction) * 0.18)`
    - `total = subtotal - reduction + tax`
  - **Exact Python `Decimal` Equivalent**:
    - For non-negative taxable amounts (`subtotal - reduction >= 0`), JavaScript `Math.round(x)` rounds `.5` **up** (`+infinity`), whereas Python's built-in `round()` uses banker's rounding (`ROUND_HALF_EVEN`).
    - Therefore, Python **must** compute:
      `tax_amount = ((subtotal - discount_amount) * Decimal('0.18')).quantize(Decimal('1'), rounding=ROUND_HALF_UP)`
      and store it as `DECIMAL(12, 2)` (e.g., `180.00`).
    - `total_amount = (subtotal - discount_amount + tax_amount).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)`.
  - **Preserving Historical Records**: Imported invoices retain their exact stored `subtotal`, `discount_amount`, `tax_amount`, `total_amount`, `paid_amount`, and `outstanding_balance = total_amount - paid_amount` verbatim without recalculating historical rows.
  - **Purchase & Return Amounts**:
    - `purchase_items.line_total = (unit_cost * quantity).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)`
    - `purchases.total_amount = sum(line_total)`
    - Full return restores `products.stock += qty` and adjusts customer balance via `max(Decimal('0.00'), customer.balance - (invoice.total_amount - invoice.paid_amount))`.

---

## 8. Transaction Safety & Atomic Boundaries

All stock-mutating and balance-mutating workflows execute inside a single ACID transaction (`BEGIN ... COMMIT`, automatic `ROLLBACK` on any validation or SQL error). When locking multiple `products` rows, rows are locked in deterministic ascending `id` order (`ORDER BY id ASC`) to prevent deadlocks.

1. **Invoice Completion & Stock Deduction (`completeInvoice`)**:
   - Lock all cart `products` rows (`SELECT ... FOR UPDATE ORDER BY id ASC`) -> verify `is_active = 1` and `stock >= qty` for every item -> deduct `products.stock -= qty` -> insert `invoices` and `invoice_items` -> if `total_amount - paid_amount > 0` and `customer_id` is present, lock `customers` row (`FOR UPDATE`) and increment `balance += (total_amount - paid_amount)` -> insert `stock_movements` (`quantity = -qty`, `movement_kind = 'sale'`).
2. **Purchase Recording & Stock Addition**:
   - Lock `products` row(s) and `suppliers` row (`FOR UPDATE`) -> insert `purchases` and `purchase_items` -> increment `products.stock += qty` -> increment `suppliers.balance += total_amount` -> insert `stock_movements` (`quantity = +qty`, `movement_kind = 'purchase'`).
3. **Stock Adjustments (`adjustStock`)**:
   - Lock `products` row (`FOR UPDATE`) -> validate non-zero integer `delta` and `stock + delta >= 0` -> update `products.stock += delta` -> insert `stock_movements` (`movement_kind` = `'adjustment_in'` / `'adjustment_out'` / `'restock'`).
4. **Returns & Stock Restoration (`processFullReturn` / Partial Return)**:
   - Lock `invoices` row (`FOR UPDATE`) -> verify `return_status != 'full'` -> lock `invoice_items` and `products` rows (`FOR UPDATE`) -> verify cumulative returned quantity `<= sold quantity` and cumulative refund `<= invoice.total_amount` -> insert `invoice_returns` and `invoice_return_items` -> update `invoices.return_status` (`'full'` or `'partial'`) -> restore `products.stock += qty` -> if `customer_id` is present and credit balance applies, lock `customers` row (`FOR UPDATE`) and reduce `balance = max(0.00, balance - balance_adjusted)` -> insert `stock_movements` (`quantity = +qty`, `movement_kind = 'return'`).
5. **Customer & Supplier Settlements**:
   - Lock `customers` or `suppliers` row (`FOR UPDATE`) -> verify `balance > 0` -> capture `settled_amount = balance` -> set `balance = 0.00` -> insert `audit_logs` (`event_type = 'customer_settlement' | 'supplier_settlement'`, `details_json = {"settled_amount": ...}`).

---

## 9. MySQL Version & Locking Compatibility

- **Minimum Version**: **MySQL 8.0.16+**
  - `CHECK` constraints (`stock >= 0`, `quantity <> 0`, `paid_amount <= total_amount`) are parsed and **enforced** in MySQL 8.0.16+ (MySQL 5.7 ignores `CHECK` constraints).
  - `InnoDB` supports `SELECT ... FOR UPDATE` row-level locking for concurrent POS billing, purchases, returns, and stock adjustments.
  - Native `JSON` type (5.7.8+/8.0+), `DATETIME(3)` millisecond precision, and `utf8mb4_unicode_ci` are fully supported.

---

## 10. `localStorage` Migration Safeguards

1. **Read-Only Source**: Export `localStorage['autoparts-pro-v2']` without modifying or clearing browser storage.
2. **Idempotency**: Match imported records by `legacy_id` (`PRD-...`, `CON-...`, `INV-...`, `PUR-...`, `MOV-...`) so re-runs never create duplicates.
3. **No Name-Only Auto-Linking**:
   - Historical `invoices.customer_name` / `customer_phone` and `purchases.supplier_name` are **always preserved verbatim**.
   - `customer_id` / `supplier_id` is linked **only** when a reliable unique match exists (e.g., exact unique `name + phone` match). If multiple contacts match or phone is missing/ambiguous, `customer_id` / `supplier_id` stays `NULL` and the record is flagged in the migration review report for manual linking.
4. **Movement Splitting**:
   - Legacy `Movement` rows with `quantity != 0` and resolved `product_id` migrate to `stock_movements`.
   - Legacy `Movement` rows with `quantity == 0` (settlements, six-month archive logs) migrate to `audit_logs`.
   - Any `Movement` with `quantity != 0` whose `product_id` cannot be resolved is flagged in the validation report (never silently discarded).
5. **Transaction & Rollback**: Entire import runs inside a transaction; any fatal schema error rolls back cleanly, leaving `localStorage` intact.

---

## 11. Remaining Approval Decisions

1. **Duplicate Legacy SKUs**: Confirm keeping `INDEX (shop_id, sku)` non-unique during initial migration and flagging duplicate SKUs for cleanup before adding a `UNIQUE` constraint.
2. **Ambiguous Historical Invoice/Purchase Contacts**: Confirm leaving `customer_id` / `supplier_id` as `NULL` (preserving `customer_name`, `customer_phone`, `supplier_name`) when no unique reliable match exists, and flagging them for manual review.
3. **Returns Schema**: Confirm 1:N `invoice_returns` + `return_status ENUM('none', 'partial', 'full')` so partial returns can be added later without schema changes while preserving current full-return behavior.
4. **Staff Claim Flow**: Confirm preserving `Store.staff` in `shop_staff` with `user_id = NULL` (no placeholder `users` or dummy passwords) until an Admin links real credentials in Phase B3.
