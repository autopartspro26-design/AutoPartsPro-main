import type { BackendRole } from './auth';

// 1. Common Pagination & Filter Types
export interface PaginationMeta {
  page: number;
  per_page: number;
  total: number;
  pages: number;
}

export interface PaginatedResponse<T> {
  items: T[];
  pagination: PaginationMeta;
}

// 2. Shop Profile
export interface ShopProfileDto {
  id: number;
  name: string;
  gstin: string | null;
  address: string | null;
  phone: string | null;
  max_billing_staff_discount_percent?: number;
  is_active: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface ShopResponse {
  shop: ShopProfileDto;
}

export interface UpdateShopRequest {
  name?: string;
  gstin?: string | null;
  address?: string | null;
  phone?: string | null;
  max_billing_staff_discount_percent?: number;
}

// 3. Products & Lookup
export interface ProductDto {
  id: number;
  shop_id: number;
  name: string;
  sku: string;
  barcode: string;
  brand: string;
  category: string;
  vehicle_make: string;
  vehicle_model: string;
  vehicle_year: string;
  vehicle_variant: string;
  part_number: string;
  cost_price?: string; // Omitted by backend for Billing Staff
  selling_price: string;
  stock: number;
  min_stock: number;
  rack_location: string;
  description: string | null;
  image_url: string | null;
  is_active: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface ProductListParams {
  page?: number;
  per_page?: number;
  q?: string;
  category?: string;
  stock_status?: '' | 'all' | 'in' | 'low' | 'out';
  vehicle_make?: string;
  vehicle_model?: string;
  include_inactive?: boolean;
}

export type ProductListResponse = PaginatedResponse<ProductDto>;

export interface ProductDetailResponse {
  product: ProductDto;
}

export interface CreateProductRequest {
  name: string;
  sku: string;
  barcode: string;
  brand?: string;
  category?: string;
  vehicle_make?: string;
  vehicle_model?: string;
  vehicle_year?: string;
  vehicle_variant?: string;
  part_number?: string;
  cost_price?: string | number;
  selling_price?: string | number;
  stock?: number;
  min_stock?: number;
  rack_location?: string;
  description?: string | null;
  image_url?: string | null;
}

export type UpdateProductRequest = Partial<Omit<CreateProductRequest, 'stock'>>;

// 4. Staff & Invitations
export interface StaffMemberDto {
  id: number;
  shop_id: number;
  user_id: number | null;
  display_name: string;
  email: string | null;
  role: BackendRole;
  is_active: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export type InvitationStatus = 'pending' | 'accepted' | 'revoked' | 'expired';

export interface StaffInvitationDto {
  id: number;
  shop_id: number;
  invited_email: string;
  invited_name: string;
  role: BackendRole;
  status: InvitationStatus;
  expires_at: string | null;
  last_sent_at: string | null;
  accepted_at: string | null;
  revoked_at: string | null;
  created_at: string | null;
}

export interface StaffListResponse {
  staff: StaffMemberDto[];
  invitations: StaffInvitationDto[];
}

export interface StaffDetailResponse {
  staff: StaffMemberDto;
}

export interface InvitationResponse {
  invitation: StaffInvitationDto;
}

export interface CreateInvitationRequest {
  email: string;
  name: string;
  role: Exclude<BackendRole, 'Shop Owner'>;
}

export interface AcceptInvitationRequest {
  token: string;
  email?: string;
  full_name?: string;
  password?: string;
}

export interface AcceptInvitationResponse {
  status: string;
  message: string;
  requires_email_verification?: boolean;
  staff?: StaffMemberDto;
}

export interface UpdateStaffRoleRequest {
  role: Exclude<BackendRole, 'Shop Owner'>;
}

export interface UpdateStaffStatusRequest {
  is_active: boolean;
}

// 5 & 6. Customers & Suppliers
export interface ContactDto {
  id: number;
  shop_id: number;
  name: string;
  phone: string;
  email: string;
  address: string;
  gstin: string;
  balance: string;
  is_active: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface ContactListParams {
  page?: number;
  per_page?: number;
  q?: string;
  include_inactive?: boolean;
}

export type CustomerListResponse = PaginatedResponse<ContactDto>;
export type SupplierListResponse = PaginatedResponse<ContactDto>;

export interface CustomerDetailResponse {
  customer: ContactDto;
}

export interface SupplierDetailResponse {
  supplier: ContactDto;
}

export interface CreateContactRequest {
  name: string;
  phone: string;
  email?: string;
  address?: string;
  gstin?: string;
}

export type UpdateContactRequest = Partial<CreateContactRequest>;

// 7 & 8. Inventory, Stock Movements & Adjustments
export type StockStatus = 'in_stock' | 'low_stock' | 'out_of_stock';
export type MovementKind =
  | 'purchase'
  | 'return'
  | 'restock'
  | 'sale'
  | 'adjustment_in'
  | 'adjustment_out'
  | 'initial';

export interface InventoryItemDto extends ProductDto {
  stock_status: StockStatus;
  stock_value?: string; // Omitted for Billing Staff
}

export interface InventorySummaryDto {
  total_active_items: number;
  low_stock_count: number;
  out_of_stock_count: number;
  total_valuation?: string; // Omitted when include_cost is false
}

export interface InventoryListParams {
  page?: number;
  per_page?: number;
  q?: string;
  category?: string;
  stock_status?: '' | 'all' | 'in' | 'low' | 'out';
  include_inactive?: boolean;
}

export interface InventoryListResponse extends PaginatedResponse<InventoryItemDto> {
  summary: InventorySummaryDto;
}

export interface StockMovementDto {
  id: number;
  shop_id: number;
  movement_code: string;
  product_id: number;
  product_name: string;
  quantity: number;
  movement_kind: MovementKind;
  reason: string;
  reference_type: string | null;
  reference_id: number | null;
  user_id: number | null;
  actor_role: string;
  occurred_at: string | null;
}

export interface StockMovementListParams {
  page?: number;
  per_page?: number;
  product_id?: number;
  movement_kind?: '' | MovementKind;
  date_from?: string;
  date_to?: string;
  q?: string;
}

export type StockMovementListResponse = PaginatedResponse<StockMovementDto>;

export interface ProductStockHistoryResponse extends PaginatedResponse<StockMovementDto> {
  product: InventoryItemDto;
}

export interface CreateStockAdjustmentRequest {
  product_id: number;
  quantity: number;
  reason: string;
}

export interface StockAdjustmentResponse {
  product: InventoryItemDto;
  movement: StockMovementDto;
}

// 9. Purchases
export interface PurchaseItemDto {
  id: number;
  shop_id: number;
  purchase_id: number;
  product_id: number;
  product_name: string;
  unit_cost: string;
  quantity: number;
  line_total: string;
}

export interface PurchaseDto {
  id: number;
  shop_id: number;
  purchase_number: string;
  supplier_id: number | null;
  supplier_name: string;
  purchased_at: string | null;
  total_amount: string;
  created_by_user_id: number | null;
  created_at: string | null;
  items: PurchaseItemDto[];
}

export interface PurchaseListParams {
  page?: number;
  per_page?: number;
  supplier_id?: number;
  date_from?: string;
  date_to?: string;
  q?: string;
}

export type PurchaseListResponse = PaginatedResponse<PurchaseDto>;

export interface PurchaseDetailResponse {
  purchase: PurchaseDto;
}

export interface CreatePurchaseRequest {
  supplier_id: number;
  items: Array<{
    product_id: number;
    quantity: number;
  }>;
}

// 10. Invoices
export type InvoicePaymentMethod = 'Cash' | 'UPI' | 'Card' | 'Credit';
export type InvoicePaymentStatus = 'paid' | 'partial' | 'unpaid';
export type InvoiceReturnStatus = 'none' | 'partial' | 'full';

export interface InvoiceItemDto {
  id: number;
  shop_id: number;
  invoice_id: number;
  product_id: number;
  product_name: string;
  sku: string;
  unit_price: string;
  cost_price_snapshot?: string | null; // Omitted for Billing Staff; null for historical unknowns
  quantity: number;
  line_total: string;
}

export interface InvoiceDto {
  id: number;
  shop_id: number;
  invoice_number: string;
  customer_id: number | null;
  customer_name: string;
  customer_phone: string;
  issued_at: string | null;
  subtotal: string;
  discount_amount: string;
  tax_amount: string;
  total_amount: string;
  paid_amount: string;
  balance_due: string;
  payment_method: InvoicePaymentMethod;
  payment_status: InvoicePaymentStatus;
  return_status: InvoiceReturnStatus;
  created_by_user_id: number | null;
  created_at: string | null;
  items: InvoiceItemDto[];
}

export interface InvoiceListParams {
  page?: number;
  per_page?: number;
  customer_id?: number;
  payment_status?: '' | InvoicePaymentStatus;
  return_status?: '' | InvoiceReturnStatus;
  date_from?: string;
  date_to?: string;
  q?: string;
}

export type InvoiceListResponse = PaginatedResponse<InvoiceDto>;

export interface InvoiceDetailResponse {
  invoice: InvoiceDto;
}

export interface CreateInvoiceRequest {
  customer_id?: number | null;
  customer_name?: string;
  customer_phone?: string;
  discount_percent?: number;
  payment_method: InvoicePaymentMethod;
  paid_amount?: string | number;
  items: Array<{
    product_id: number;
    quantity: number;
  }>;
}

// 11. Returns
export interface InvoiceReturnItemDto {
  id: number;
  shop_id: number;
  invoice_id: number;
  return_id: number;
  invoice_item_id: number;
  product_id: number;
  quantity: number;
  refund_amount: string;
}

export interface InvoiceReturnDto {
  id: number;
  shop_id: number;
  invoice_id: number;
  invoice_number: string | null;
  customer_name: string | null;
  return_type: 'full' | 'partial';
  processed_by_user_id: number | null;
  refund_amount: string;
  balance_adjusted: string;
  returned_at: string | null;
  notes: string | null;
  items: InvoiceReturnItemDto[];
}

export interface ReturnListParams {
  page?: number;
  per_page?: number;
  invoice_id?: number;
  return_type?: '' | 'full' | 'partial';
  date_from?: string;
  date_to?: string;
  q?: string;
}

export type ReturnListResponse = PaginatedResponse<InvoiceReturnDto>;

export interface InvoiceReturnsHistoryResponse {
  invoice_id: number;
  invoice_number: string;
  return_status: InvoiceReturnStatus;
  returns: InvoiceReturnDto[];
}

export interface CreateInvoiceReturnRequest {
  items?: Array<{
    invoice_item_id: number;
    quantity: number;
  }>;
  restock?: boolean;
  notes?: string | null;
}

export interface CreateInvoiceReturnResponse {
  return: InvoiceReturnDto;
  invoice: InvoiceDto;
}

// 12. Dashboard
export type DashboardPeriod = 'today' | 'yesterday' | 'week';

export interface DashboardSummaryDto {
  daily_sales: {
    invoice_count: number;
    total: string;
  };
  monthly_sales: {
    active_invoice_count: number;
    returned_invoice_count: number;
    total: string;
  };
  products: {
    active_count: number;
    total_stock_units: number;
    stock_valuation: string;
    low_stock_count: number;
    out_of_stock_count: number;
    low_and_out_count: number;
  };
  customer_outstanding: {
    accounts_due: number;
    total: string;
  };
  period_metrics: {
    period: DashboardPeriod;
    revenue: string;
    gross_profit: {
      net_sales_excl_tax: string;
      known_cogs: string;
      known_gross_profit: string;
      unknown_cost_items_count: number;
      is_complete: boolean;
    };
    top_products: Array<{
      product_id: number;
      product_name: string;
      sku: string;
      units_sold: number;
      revenue: string;
    }>;
    seven_day_series: Array<{
      date: string;
      sales_total: string;
    }>;
  };
  recent_activity: {
    stock_movements: StockMovementDto[];
    audit_events: ActivityLogDto[];
  };
}

// 13. Reports & CSV Exports
export type ReportScopeDto = 'daily' | 'monthly' | 'six_month';
export type ReportExportType =
  | 'stock_valuation'
  | 'low_stock'
  | 'customer_outstanding'
  | 'supplier_outstanding'
  | 'purchases'
  | 'product_sales'
  | 'reconciliation'
  | 'payment_methods'
  | 'gross_profit'
  | 'archived_periods'
  | 'active_sales';

export interface ProductReconciliationDto {
  product_id: number;
  name: string;
  sku: string;
  category: string;
  brand: string;
  rack: string;
  cost_price: string;
  selling_price: string;
  opening_stock: number;
  incoming_purchases: number;
  incoming_restocks: number;
  incoming_returns: number;
  incoming_other: number;
  incoming_total: number;
  outgoing_sales: number;
  outgoing_adjustments: number;
  outgoing_total: number;
  closing_stock: number;
  billed_qty: number;
  sales_revenue: string;
  purchase_value: string;
  closing_valuation: string;
}

export interface PeriodReportParams {
  scope?: ReportScopeDto;
  key?: string;
  date_from?: string;
  date_to?: string;
  page?: number;
  per_page?: number;
}

export interface ReportExportParams {
  type: ReportExportType;
  scope?: ReportScopeDto;
  key?: string;
  date_from?: string;
  date_to?: string;
}

export interface PeriodReportTotalsDto {
  opening_units: number;
  incoming_units: number;
  outgoing_units: number;
  closing_units: number;
  gross_sales: string;
  returns_total: string;
  net_sales: string;
  total_discount: string;
  total_tax: string;
  purchase_total: string;
  net_sales_excl_tax: string;
  known_cogs: string;
  known_gross_profit: string;
  unknown_cost_items_count: number;
  is_complete: boolean;
  closing_valuation: string;
}

export interface PeriodReportResponse {
  period: {
    key: string;
    label: string;
    scope: ReportScopeDto | 'custom';
    start_date: string;
    end_date: string;
    is_completed: boolean;
  };
  totals: PeriodReportTotalsDto;
  payment_methods: Record<InvoicePaymentMethod, string>;
  counts: {
    active_invoices: number;
    returned_invoices: number;
  };
  existing_archive: {
    id: number;
    archive_code: string;
    period_key: string;
    period_label: string;
    archived_at: string | null;
  } | null;
  reconciliation: PaginatedResponse<ProductReconciliationDto>;
}

// 14. Six-Month Archives & Backups
export interface ArchiveRecordCountsDto {
  products: number;
  invoices: number;
  active_invoices: number;
  returned_invoices: number;
  purchases: number;
  movements: number;
}

export interface SixMonthArchiveDto {
  id: number;
  shop_id: number;
  archive_code: string;
  period_key: string;
  period_label: string;
  start_date: string | null;
  end_date: string | null;
  archived_at: string | null;
  archived_by_user_id: number | null;
  archived_by_role: string;
  pdf_initiated_at: string | null;
  backup_initiated_at: string | null;
  notes: string | null;
  record_counts: ArchiveRecordCountsDto;
  totals: PeriodReportTotalsDto;
  invoice_ids?: number[];
  purchase_ids?: number[];
  movement_ids?: number[];
  product_snapshot?: ProductReconciliationDto[];
}

export interface PendingArchivePeriodDto {
  key: string;
  label: string;
  start_date: string;
  end_date: string;
  is_completed: boolean;
}

export interface ArchiveListParams {
  page?: number;
  per_page?: number;
  year?: string;
  q?: string;
  sort?: 'newest' | 'oldest';
}

export interface ArchiveListResponse extends PaginatedResponse<SixMonthArchiveDto> {
  pending_periods: PendingArchivePeriodDto[];
}

export interface ArchiveDetailResponse {
  archive: SixMonthArchiveDto;
}

export interface CreateArchiveRequest {
  period_key: string;
  confirm_review: true;
  notes?: string | null;
  pdf_initiated_at?: string | null;
  backup_initiated_at?: string | null;
}

export interface ArchiveBackupPayloadDto {
  schema_version: string;
  exported_at: string;
  shop: {
    id: number;
    name: string;
  };
  archive: SixMonthArchiveDto;
  summary: PeriodReportTotalsDto;
  record_counts: ArchiveRecordCountsDto;
  product_snapshot: ProductReconciliationDto[];
  records: {
    invoices: InvoiceDto[];
    purchases: PurchaseDto[];
    movements: StockMovementDto[];
  };
}

// 15. Activity Logs
export interface ActivityLogDto {
  id: number;
  shop_id: number;
  event_type: string;
  entity_type: string;
  entity_id: number | null;
  entity_label: string;
  summary: string;
  details: Record<string, unknown> | null;
  actor_user_id: number | null;
  actor_role: string;
  occurred_at: string | null;
}

export interface ActivityLogListParams {
  page?: number;
  per_page?: number;
  event_type?: string;
  entity_type?: string;
  actor_user_id?: number;
  actor_role?: string;
  date_from?: string;
  date_to?: string;
  q?: string;
}

export type ActivityLogListResponse = PaginatedResponse<ActivityLogDto>;

export interface ActivityLogDetailResponse {
  activity: ActivityLogDto;
}

// 17. Customer Payments
export type PaymentCollectionMethod = 'Cash' | 'UPI' | 'Card';

export interface CustomerPaymentAllocationDto {
  id: number;
  invoice_id: number;
  invoice_number: string | null;
  allocated_amount: string;
}

export interface CustomerPaymentDto {
  id: number;
  shop_id: number;
  payment_number: string;
  customer_id: number | null;
  amount: string;
  payment_method: PaymentCollectionMethod;
  paid_at: string | null;
  notes: string | null;
  created_by_user_id: number | null;
  created_by_name: string | null;
  created_at: string | null;
  allocations: CustomerPaymentAllocationDto[];
}

export interface CustomerPaymentListParams {
  page?: number;
  per_page?: number;
}

export type CustomerPaymentListResponse = PaginatedResponse<CustomerPaymentDto>;

export interface CreateCustomerPaymentAllocationRequest {
  invoice_id: number;
  allocated_amount: string | number;
}

export interface CreateCustomerPaymentRequest {
  amount: string | number;
  payment_method: PaymentCollectionMethod;
  notes?: string | null;
  allocations: CreateCustomerPaymentAllocationRequest[];
}

export interface UpdatedPaymentInvoiceDto {
  id: number;
  invoice_number: string;
  paid_amount: string;
  balance_due: string;
  payment_status: InvoicePaymentStatus;
}

export interface CreateCustomerPaymentResponse {
  payment: CustomerPaymentDto;
  customer_balance: string;
  updated_invoices: UpdatedPaymentInvoiceDto[];
}

// 18. Combined POS Checkout (Invoice + Old Dues Settlement)
export interface CombinedCheckoutOldAllocationRequest {
  invoice_id: number;
  allocated_amount: string | number;
}

export interface CombinedCheckoutRequest {
  customer_id: number;
  discount_percent?: number;
  payment_method: PaymentCollectionMethod;
  total_tendered: string | number;
  notes?: string | null;
  items: Array<{
    product_id: number;
    quantity: number;
  }>;
  old_invoice_allocations: CombinedCheckoutOldAllocationRequest[];
  new_invoice_allocated_amount: string | number;
}

export interface CombinedCheckoutResponse {
  invoice: InvoiceDto;
  payment: CustomerPaymentDto;
  customer_balance: string;
  updated_invoices: UpdatedPaymentInvoiceDto[];
}
