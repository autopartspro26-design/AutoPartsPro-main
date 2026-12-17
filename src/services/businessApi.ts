import { apiDownloadBlob, apiRequest, type BlobDownloadResult } from './apiClient';
import type {
  AcceptInvitationRequest,
  AcceptInvitationResponse,
  ActivityLogDetailResponse,
  ActivityLogListParams,
  ActivityLogListResponse,
  ArchiveDetailResponse,
  ArchiveListParams,
  ArchiveListResponse,
  CombinedCheckoutRequest,
  CombinedCheckoutResponse,
  ContactListParams,
  CreateArchiveRequest,
  CreateContactRequest,
  CreateCustomerPaymentRequest,
  CreateCustomerPaymentResponse,
  CreateInvitationRequest,
  CreateInvoiceRequest,
  CreateInvoiceReturnRequest,
  CreateInvoiceReturnResponse,
  CreateProductRequest,
  CreatePurchaseRequest,
  CreateStockAdjustmentRequest,
  CustomerDetailResponse,
  CustomerListResponse,
  CustomerPaymentListParams,
  CustomerPaymentListResponse,
  DashboardPeriod,
  DashboardSummaryDto,
  InventoryListParams,
  InventoryListResponse,
  InvitationResponse,
  InvoiceDetailResponse,
  InvoiceListParams,
  InvoiceListResponse,
  InvoiceReturnsHistoryResponse,
  PeriodReportParams,
  PeriodReportResponse,
  ProductDetailResponse,
  ProductListParams,
  ProductListResponse,
  ProductStockHistoryResponse,
  PurchaseDetailResponse,
  PurchaseListParams,
  PurchaseListResponse,
  ReportExportParams,
  ReturnListParams,
  ReturnListResponse,
  ShopResponse,
  StaffDetailResponse,
  StaffListResponse,
  StockAdjustmentResponse,
  StockMovementListParams,
  StockMovementListResponse,
  SupplierDetailResponse,
  SupplierListResponse,
  UpdateContactRequest,
  UpdateProductRequest,
  UpdateShopRequest,
  UpdateStaffRoleRequest,
  UpdateStaffStatusRequest,
} from '../types/api';

function buildQueryString(params?: object): string {
  if (!params) return '';
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params as Record<string, unknown>)) {
    if (value === undefined || value === null || value === '') {
      continue;
    }
    search.set(key, String(value));
  }
  const qs = search.toString();
  return qs ? `?${qs}` : '';
}

export const shopApi = {
  getProfile(): Promise<ShopResponse> {
    return apiRequest<ShopResponse>('/api/shop', { method: 'GET' });
  },

  updateProfile(payload: UpdateShopRequest): Promise<ShopResponse> {
    return apiRequest<ShopResponse>('/api/shop', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },
};

export const productsApi = {
  list(params?: ProductListParams): Promise<ProductListResponse> {
    return apiRequest<ProductListResponse>(`/api/products${buildQueryString(params)}`, {
      method: 'GET',
    });
  },

  getById(productId: number): Promise<ProductDetailResponse> {
    return apiRequest<ProductDetailResponse>(`/api/products/${productId}`, {
      method: 'GET',
    });
  },

  lookupByCode(code: string): Promise<ProductDetailResponse> {
    return apiRequest<ProductDetailResponse>(
      `/api/products/lookup${buildQueryString({ code })}`,
      { method: 'GET' }
    );
  },

  create(payload: CreateProductRequest): Promise<ProductDetailResponse> {
    return apiRequest<ProductDetailResponse>('/api/products', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  update(productId: number, payload: UpdateProductRequest): Promise<ProductDetailResponse> {
    return apiRequest<ProductDetailResponse>(`/api/products/${productId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  deactivate(productId: number): Promise<ProductDetailResponse> {
    return apiRequest<ProductDetailResponse>(`/api/products/${productId}`, {
      method: 'DELETE',
    });
  },
};

export const staffApi = {
  list(): Promise<StaffListResponse> {
    return apiRequest<StaffListResponse>('/api/staff', { method: 'GET' });
  },

  getById(staffId: number): Promise<StaffDetailResponse> {
    return apiRequest<StaffDetailResponse>(`/api/staff/${staffId}`, { method: 'GET' });
  },

  createInvitation(payload: CreateInvitationRequest): Promise<InvitationResponse> {
    return apiRequest<InvitationResponse>('/api/staff/invitations', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  acceptInvitation(payload: AcceptInvitationRequest): Promise<AcceptInvitationResponse> {
    return apiRequest<AcceptInvitationResponse>('/api/staff/invitations/accept', {
      method: 'POST',
      auth: false,
      body: JSON.stringify(payload),
    });
  },

  resendInvitation(invitationId: number): Promise<InvitationResponse> {
    return apiRequest<InvitationResponse>(`/api/staff/invitations/${invitationId}/resend`, {
      method: 'POST',
    });
  },

  revokeInvitation(invitationId: number): Promise<InvitationResponse> {
    return apiRequest<InvitationResponse>(`/api/staff/invitations/${invitationId}`, {
      method: 'DELETE',
    });
  },

  updateRole(staffId: number, payload: UpdateStaffRoleRequest): Promise<StaffDetailResponse> {
    return apiRequest<StaffDetailResponse>(`/api/staff/${staffId}/role`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  updateStatus(staffId: number, payload: UpdateStaffStatusRequest): Promise<StaffDetailResponse> {
    return apiRequest<StaffDetailResponse>(`/api/staff/${staffId}/status`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },
};

export const customersApi = {
  list(params?: ContactListParams): Promise<CustomerListResponse> {
    return apiRequest<CustomerListResponse>(`/api/customers${buildQueryString(params)}`, {
      method: 'GET',
    });
  },

  getById(customerId: number): Promise<CustomerDetailResponse> {
    return apiRequest<CustomerDetailResponse>(`/api/customers/${customerId}`, {
      method: 'GET',
    });
  },

  create(payload: CreateContactRequest): Promise<CustomerDetailResponse> {
    return apiRequest<CustomerDetailResponse>('/api/customers', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  update(customerId: number, payload: UpdateContactRequest): Promise<CustomerDetailResponse> {
    return apiRequest<CustomerDetailResponse>(`/api/customers/${customerId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  deactivate(customerId: number): Promise<CustomerDetailResponse> {
    return apiRequest<CustomerDetailResponse>(`/api/customers/${customerId}`, {
      method: 'DELETE',
    });
  },
};

export const suppliersApi = {
  list(params?: ContactListParams): Promise<SupplierListResponse> {
    return apiRequest<SupplierListResponse>(`/api/suppliers${buildQueryString(params)}`, {
      method: 'GET',
    });
  },

  getById(supplierId: number): Promise<SupplierDetailResponse> {
    return apiRequest<SupplierDetailResponse>(`/api/suppliers/${supplierId}`, {
      method: 'GET',
    });
  },

  create(payload: CreateContactRequest): Promise<SupplierDetailResponse> {
    return apiRequest<SupplierDetailResponse>('/api/suppliers', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  update(supplierId: number, payload: UpdateContactRequest): Promise<SupplierDetailResponse> {
    return apiRequest<SupplierDetailResponse>(`/api/suppliers/${supplierId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  },

  deactivate(supplierId: number): Promise<SupplierDetailResponse> {
    return apiRequest<SupplierDetailResponse>(`/api/suppliers/${supplierId}`, {
      method: 'DELETE',
    });
  },
};

export const inventoryApi = {
  list(params?: InventoryListParams): Promise<InventoryListResponse> {
    return apiRequest<InventoryListResponse>(`/api/inventory${buildQueryString(params)}`, {
      method: 'GET',
    });
  },

  listMovements(params?: StockMovementListParams): Promise<StockMovementListResponse> {
    return apiRequest<StockMovementListResponse>(
      `/api/stock-movements${buildQueryString(params)}`,
      { method: 'GET' }
    );
  },

  getProductHistory(
    productId: number,
    params?: Omit<StockMovementListParams, 'product_id' | 'q'>
  ): Promise<ProductStockHistoryResponse> {
    return apiRequest<ProductStockHistoryResponse>(
      `/api/products/${productId}/stock-history${buildQueryString(params)}`,
      { method: 'GET' }
    );
  },

  createAdjustment(payload: CreateStockAdjustmentRequest): Promise<StockAdjustmentResponse> {
    return apiRequest<StockAdjustmentResponse>('/api/inventory/adjustments', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
};

export const purchasesApi = {
  list(params?: PurchaseListParams): Promise<PurchaseListResponse> {
    return apiRequest<PurchaseListResponse>(`/api/purchases${buildQueryString(params)}`, {
      method: 'GET',
    });
  },

  getById(purchaseId: number): Promise<PurchaseDetailResponse> {
    return apiRequest<PurchaseDetailResponse>(`/api/purchases/${purchaseId}`, {
      method: 'GET',
    });
  },

  create(payload: CreatePurchaseRequest): Promise<PurchaseDetailResponse> {
    return apiRequest<PurchaseDetailResponse>('/api/purchases', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
};

export const invoicesApi = {
  list(params?: InvoiceListParams): Promise<InvoiceListResponse> {
    return apiRequest<InvoiceListResponse>(`/api/invoices${buildQueryString(params)}`, {
      method: 'GET',
    });
  },

  getById(invoiceId: number): Promise<InvoiceDetailResponse> {
    return apiRequest<InvoiceDetailResponse>(`/api/invoices/${invoiceId}`, {
      method: 'GET',
    });
  },

  create(payload: CreateInvoiceRequest): Promise<InvoiceDetailResponse> {
    return apiRequest<InvoiceDetailResponse>('/api/invoices', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  combinedCheckout(
    payload: CombinedCheckoutRequest,
    idempotencyKey: string
  ): Promise<CombinedCheckoutResponse> {
    const cleanKey = idempotencyKey.trim();
    if (!cleanKey) {
      return Promise.reject(new Error('Idempotency-Key is required for combined checkout.'));
    }
    return apiRequest<CombinedCheckoutResponse>('/api/invoices/combined-checkout', {
      method: 'POST',
      headers: { 'Idempotency-Key': cleanKey },
      body: JSON.stringify(payload),
    });
  },
};

export const returnsApi = {
  list(params?: ReturnListParams): Promise<ReturnListResponse> {
    return apiRequest<ReturnListResponse>(`/api/returns${buildQueryString(params)}`, {
      method: 'GET',
    });
  },

  listForInvoice(invoiceId: number): Promise<InvoiceReturnsHistoryResponse> {
    return apiRequest<InvoiceReturnsHistoryResponse>(`/api/invoices/${invoiceId}/returns`, {
      method: 'GET',
    });
  },

  createForInvoice(
    invoiceId: number,
    payload: CreateInvoiceReturnRequest
  ): Promise<CreateInvoiceReturnResponse> {
    return apiRequest<CreateInvoiceReturnResponse>(`/api/invoices/${invoiceId}/returns`, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },
};

export const dashboardApi = {
  getSummary(period: DashboardPeriod = 'today'): Promise<DashboardSummaryDto> {
    return apiRequest<DashboardSummaryDto>(
      `/api/dashboard${buildQueryString({ period })}`,
      { method: 'GET' }
    );
  },
};

export const reportsApi = {
  getPeriodReport(params?: PeriodReportParams): Promise<PeriodReportResponse> {
    return apiRequest<PeriodReportResponse>(
      `/api/reports/period${buildQueryString(params)}`,
      { method: 'GET' }
    );
  },

  exportCsv(params: ReportExportParams): Promise<BlobDownloadResult> {
    return apiDownloadBlob(`/api/reports/export${buildQueryString(params)}`);
  },
};

export const archivesApi = {
  list(params?: ArchiveListParams): Promise<ArchiveListResponse> {
    return apiRequest<ArchiveListResponse>(`/api/archives${buildQueryString(params)}`, {
      method: 'GET',
    });
  },

  getById(archiveId: number): Promise<ArchiveDetailResponse> {
    return apiRequest<ArchiveDetailResponse>(`/api/archives/${archiveId}`, {
      method: 'GET',
    });
  },

  create(payload: CreateArchiveRequest): Promise<ArchiveDetailResponse> {
    return apiRequest<ArchiveDetailResponse>('/api/archives', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  downloadBackup(archiveId: number): Promise<BlobDownloadResult> {
    return apiDownloadBlob(`/api/archives/${archiveId}/backup`);
  },
};

export const activityApi = {
  list(params?: ActivityLogListParams): Promise<ActivityLogListResponse> {
    return apiRequest<ActivityLogListResponse>(
      `/api/activity-logs${buildQueryString(params)}`,
      { method: 'GET' }
    );
  },

  getById(logId: number): Promise<ActivityLogDetailResponse> {
    return apiRequest<ActivityLogDetailResponse>(`/api/activity-logs/${logId}`, {
      method: 'GET',
    });
  },
};

export const customerPaymentsApi = {
  list(
    customerId: number,
    params?: CustomerPaymentListParams
  ): Promise<CustomerPaymentListResponse> {
    return apiRequest<CustomerPaymentListResponse>(
      `/api/customers/${customerId}/payments${buildQueryString(params)}`,
      { method: 'GET' }
    );
  },

  create(
    customerId: number,
    payload: CreateCustomerPaymentRequest,
    idempotencyKey?: string
  ): Promise<CreateCustomerPaymentResponse> {
    const cleanKey = idempotencyKey?.trim();
    return apiRequest<CreateCustomerPaymentResponse>(`/api/customers/${customerId}/payments`, {
      method: 'POST',
      headers: cleanKey ? { 'Idempotency-Key': cleanKey } : undefined,
      body: JSON.stringify(payload),
    });
  },
};
