import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react';
import { formatAuthError } from './components/auth/authValidation';
import { ProfileMenu } from './components/auth/ProfileMenu';
import { Badge, danger, Icon, input, Modal, Panel, primary, secondary } from './components/UI';
import { CameraBarcodeScanner } from './components/CameraBarcodeScanner';
import { BarcodeTestLab } from './components/BarcodeTestLab';
import { CombinedCheckoutReceiptModal } from './components/payments/CombinedCheckoutReceiptModal';
import { CustomerPaymentReceiptModal } from './components/payments/CustomerPaymentReceiptModal';
import { PosCombinedSettlementPanel } from './components/payments/PosCombinedSettlementPanel';
import { computeNextPosCombinedState } from './components/payments/posCombinedState';
import { RecordCustomerPaymentModal } from './components/payments/RecordCustomerPaymentModal';
import {
  canStartStandardOrCreditCheckout,
  computeDeterministicCombinedNumbers,
  loadScopedCombinedCheckoutAttempts,
  reconcileCombinedCheckoutAttempt,
  removeScopedCombinedCheckoutAttempt,
  saveScopedCombinedCheckoutAttempt,
  type StoredCombinedCheckoutAttempt,
} from './components/payments/combinedCheckoutStorage';
import {
  classifyPaymentSubmitError,
  getPaymentAttemptScopeKey,
  type AmbiguousPaymentAttempt,
} from './components/payments/paymentAttemptState';
import {
  loadScopedPendingPaymentAttempts,
  removeScopedPendingPaymentAttempt,
  saveScopedPendingPaymentAttempt,
} from './components/payments/paymentAttemptStorage';
import { useAuth } from './context/AuthContext';
import { ApiError } from './services/apiClient';
import {
  allocatePaymentFifo,
  computeAutoCombinedCheckoutAllocation,
  buildAdjustPartPool,
  buildCombinedCheckoutRequest,
  buildCreateInvoiceRequest,
  buildCreatePurchaseRequest,
  buildCreateReturnRequest,
  canRetryCombinedCheckoutAttempt,
  computeAlreadyReturnedByItem,
  computeCombinedInvoiceTotalsPaise,
  computeRemainingReturnQuantities,
  fetchAllActiveProductsForExport,
  fetchBoundedCatalogueOptions,
  formatMovementKindMeta,
  formatPaiseToMoney,
  formatProductExportRows,
  generateIdempotencyKey,
  mapCombinedCheckoutResponseToUi,
  mapContactDtoToUi,
  mapCustomerPaymentDtoToUi,
  mapInventoryItemDtoToUi,
  mapInvoiceDtoToUi,
  mapInvoiceReturnDtoToUi,
  mapProductDtoToUi,
  mapPurchaseDtoToUi,
  mapStockFilterToApi,
  mapStockMovementDtoToUi,
  mapUiContactToCreateRequest,
  mapUiContactToUpdateRequest,
  mapUiDraftToCreateProduct,
  mapUiDraftToUpdateProduct,
  mergeSelectedOption,
  mergeUniqueById,
  parseMoneyToPaise,
  resolveDashboardExportType,
  validateContactForm,
  validateShopProfileForm,
  validateStockAdjustmentInput,
  type CatalogueFilterOptions,
  type PurchaseDraftLine,
  type UiCombinedCheckoutResult,
  type UiContact,
  type UiCustomerPayment,
  type UiInventoryItem,
  type UiInvoice,
  type UiInvoiceReturn,
  type UiPurchase,
  type UiStockMovement,
} from './services/businessAdapters';
import {
  activityApi,
  archivesApi,
  customerPaymentsApi,
  customersApi,
  dashboardApi,
  inventoryApi,
  invoicesApi,
  productsApi,
  purchasesApi,
  reportsApi,
  returnsApi,
  shopApi,
  staffApi,
  suppliersApi,
} from './services/businessApi';
import type {
  ActivityLogDto,
  DashboardPeriod,
  DashboardSummaryDto,
  InventorySummaryDto,
  InvoicePaymentStatus,
  InvoiceReturnStatus,
  MovementKind,
  PaginationMeta,
  PendingArchivePeriodDto,
  PeriodReportParams,
  PeriodReportResponse,
  ReportExportType,
  ReportScopeDto,
  ShopProfileDto,
  SixMonthArchiveDto,
  StaffInvitationDto,
  StaffMemberDto,
} from './types/api';
import { formatBackendRoleLabel, mapBackendRoleToFrontendRole, type BackendRole } from './types/auth';
import {
  barcodeService,
  billingService,
  buildDailyPeriod,
  buildMonthlyPeriod,
  buildSixMonthPeriod,
  classifyMovement,
  createSixMonthArchive,
  downloadCSV,
  emptyProductionStore,
  getAvailableSixMonthPeriods,
  getCurrentSixMonthKey,
  getPendingArchivePeriods,
  money,
  printInvoice,
  printPeriodReport,
  printUiInvoice,
  toLocalDateInput,
  toLocalMonthInput,
} from './services';
import type { Contact, Invoice, Movement, Product, Purchase, ReportScope, Role, SixMonthArchive, Store } from './types';

const navigation: [string, string][] = [
  ['Dashboard', 'grid'],
  ['Billing / POS', 'bag'],
  ['Barcode Stock Manager', 'scan'],
  ['Products', 'box'],
  ['Inventory', 'layers'],
  ['Vehicle Compatibility', 'car'],
  ['Purchases', 'cart'],
  ['Suppliers', 'users'],
  ['Customers', 'users'],
  ['Invoices', 'file'],
  ['Returns', 'back'],
  ['Reports', 'chart'],
  ['Team & Roles', 'users'],
  ['Activity Logs', 'clock'],
  ['Settings', 'settings'],
];

const descriptions: Record<string, string> = {
  Dashboard: "Real-time overview of your store's sales, inventory health, and revenue.",
  'Billing / POS': 'Fast barcode billing, customer lookup, discounts, and instant invoice printing.',
  'Barcode Stock Manager': 'Scan barcodes with USB scanner or camera to restock or register parts immediately.',
  Products: 'Comprehensive catalogue of spare parts with vehicle mapping, prices, and rack bins.',
  Inventory: 'Live stock levels, reorder alerts, and manual stock adjustments.',
  'Vehicle Compatibility': 'Filter genuine spare parts matched by vehicle make, model, and year.',
  Purchases: 'Log supplier purchase shipments, auto-update stock levels, and monitor payables.',
  Suppliers: 'Maintain vendor list, purchase ledgers, and outstanding payable balances.',
  Customers: 'Client profiles, customer purchase history, and outstanding credit tracking.',
  Invoices: 'Search and inspect all customer sales receipts with reprint and return actions.',
  Returns: 'Customer part return processing and automatic stock inventory restoration.',
  Reports: 'Detailed analytics across sales performance, inventory valuation, and tax.',
  'Team & Roles': 'Manage team members, roles, and workspace access permissions.',
  'Activity Logs': 'Audit history of all inventory adjustments, sales, and shipments.',
  Settings: 'Store name, currency, taxation, and workspace preference configuration.',
};

const blankProduct: Product = {
  id: '',
  name: '',
  sku: '',
  barcode: '',
  brand: '',
  category: 'Braking',
  manufacturer: '',
  model: '',
  year: '2020–2026',
  variant: 'All variants',
  part: '',
  cost: 0,
  price: 0,
  stock: 0,
  minimum: 5,
  rack: '',
  description: '',
  image: '',
  active: true,
};

const dateLabel = (d: string) =>
  new Date(d).toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });

const sum = (items: Invoice[]) => items.reduce((a, i) => a + i.total, 0);

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="block text-xs font-semibold text-slate-700">
      <span className="mb-1.5 block uppercase tracking-wider text-[11px] text-slate-500">{label}</span>
      {children}
    </label>
  );
}

function ProductMark({ category }: { category: string }) {
  const styles: Record<string, { bg: string; icon: string }> = {
    Lubricants: { bg: 'bg-amber-100 text-amber-700', icon: 'layers' },
    Braking: { bg: 'bg-rose-100 text-rose-700', icon: 'wrench' },
    Electrical: { bg: 'bg-blue-100 text-blue-700', icon: 'settings' },
    Transmission: { bg: 'bg-indigo-100 text-indigo-700', icon: 'box' },
    Filters: { bg: 'bg-emerald-100 text-emerald-700', icon: 'layers' },
    Cables: { bg: 'bg-purple-100 text-purple-700', icon: 'wrench' },
  };
  const s = styles[category] || { bg: 'bg-slate-100 text-slate-600', icon: 'box' };

  return (
    <span className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl font-bold shadow-xs ${s.bg}`}>
      <Icon name={s.icon} className="h-5 w-5" />
    </span>
  );
}

export default function App() {
  const [store, setStore] = useState<Store>(() => ({ ...emptyProductionStore }));
  const { user: authUser, shop: authShop, role: authRole } = useAuth();
  const role: Role = authRole ? mapBackendRoleToFrontendRole(authRole) : 'Viewer';
  const canEditBillingDiscountLimit = authRole === 'Shop Owner' || authRole === 'Admin';
  const [shopProfile, setShopProfile] = useState<ShopProfileDto | null>(null);
  const [shopLoading, setShopLoading] = useState(false);
  const [shopSaving, setShopSaving] = useState(false);
  const [shopError, setShopError] = useState<string | null>(null);
  const [shopForm, setShopForm] = useState({
    name: authShop?.name || '',
    gstin: '',
    phone: '',
    address: '',
    maxBillingStaffDiscountPercent: '15',
  });
  const configuredBillingDiscountLimit =
    typeof shopProfile?.max_billing_staff_discount_percent === 'number' &&
    Number.isFinite(shopProfile.max_billing_staff_discount_percent)
      ? shopProfile.max_billing_staff_discount_percent
      : 15;
  const maxPosDiscount = role === 'Admin / Owner' ? 100 : configuredBillingDiscountLimit;
  const activeShopName = shopProfile?.name || authShop?.name || 'AutoParts Pro';
  const actorName = authUser?.full_name || (authRole ? formatBackendRoleLabel(authRole) : role);
  const [page, setPage] = useState(() => (role === 'Billing Staff' ? 'Billing / POS' : 'Dashboard'));
  const [search, setSearch] = useState('');
  const [period, setPeriod] = useState('This week');
  const [range, setRange] = useState({
    from: new Date(Date.now() - 7 * 86400000).toISOString().slice(0, 10),
    to: new Date().toISOString().slice(0, 10),
  });
  const [toast, setToast] = useState('');
  const [modal, setModal] = useState<string | null>(null);
  const [draft, setDraft] = useState<Product>({ ...blankProduct });
  const [scan, setScan] = useState('');
  const [found, setFound] = useState<Product | null>(null);
  const [unknown, setUnknown] = useState(false);
  const [qty, setQty] = useState(1);
  const [cart, setCart] = useState<{ product: Product; qty: number }[]>([]);
  const [customer, setCustomer] = useState('Walk-in Customer');
  const [phone, setPhone] = useState('');
  const [discount, setDiscount] = useState(0);
  const [method, setMethod] = useState('Cash');
  const [payment, setPayment] = useState('');
  const [selectedInvoice, setSelectedInvoice] = useState<Invoice | null>(null);
  const [category, setCategory] = useState('All categories');
  const [vehicle, setVehicle] = useState('All manufacturers');
  const [model, setModel] = useState('');
  const [stockFilter, setStockFilter] = useState('All stock');
  const [report, setReport] = useState('Sales overview');
  const [contact, setContact] = useState<Contact>({
    id: '',
    name: '',
    phone: '',
    email: '',
    address: '',
    gst: '',
    balance: 0,
  });
  const [purchaseProduct, setPurchaseProduct] = useState('');
  const [supplier, setSupplier] = useState('');
  const [purchaseDateFilter, setPurchaseDateFilter] = useState('');
  const [selectedPurchase, setSelectedPurchase] = useState<Purchase | null>(null);
  const [invoiceDateFilter, setInvoiceDateFilter] = useState('');
  const [invoiceMethodFilter, setInvoiceMethodFilter] = useState('All methods');
  const [invoiceStatusFilter, setInvoiceStatusFilter] = useState('All statuses');
  const [returnDateFilter, setReturnDateFilter] = useState('');
  const [returnStatusFilter, setReturnStatusFilter] = useState('All invoices');
  const [mobileNav, setMobileNav] = useState(false);
  const [reportScope, setReportScope] = useState<ReportScope>('six_month');
  const [reportDatePreset, setReportDatePreset] = useState<
    'scope' | 'today' | 'yesterday' | 'this_week' | 'this_month' | 'last_month' | 'this_year' | 'custom'
  >('scope');
  const [reportCustomRange, setReportCustomRange] = useState(() => ({
    from: toLocalDateInput(new Date(Date.now() - 6 * 86400000)),
    to: toLocalDateInput(),
  }));
  const [reportDate, setReportDate] = useState(() => toLocalDateInput());
  const [reportMonth, setReportMonth] = useState(() => toLocalMonthInput());
  const [sixMonthKey, setSixMonthKey] = useState(() => getCurrentSixMonthKey());
  const [archiveTarget, setArchiveTarget] = useState<string | null>(null);
  const [archiveConfirmed, setArchiveConfirmed] = useState(false);
  const [archiveNotes, setArchiveNotes] = useState('');
  const [archivePdfInitiatedAt, setArchivePdfInitiatedAt] = useState<string | undefined>(undefined);
  const [archiveBackupInitiatedAt, setArchiveBackupInitiatedAt] = useState<string | undefined>(undefined);
  const [selectedArchive, setSelectedArchive] = useState<SixMonthArchive | null>(null);
  const [archiveSearch, setArchiveSearch] = useState('');
  const [archiveYearFilter, setArchiveYearFilter] = useState('All years');
  const [archiveSort, setArchiveSort] = useState<'newest' | 'oldest'>('newest');
  const [settingsTab, setSettingsTab] = useState<
    'business' | 'preferences' | 'inventory' | 'data'
  >('business');
  const [editingStaffIndex, setEditingStaffIndex] = useState<number | null>(null);
  const [apiProducts, setApiProducts] = useState<Product[]>([]);
  const [apiProductsPagination, setApiProductsPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [apiProductsPage, setApiProductsPage] = useState(1);
  const [apiProductsLoading, setApiProductsLoading] = useState(false);
  const [apiProductsError, setApiProductsError] = useState<string | null>(null);
  const [catalogueOptions, setCatalogueOptions] = useState<CatalogueFilterOptions>({
    categories: [],
    manufacturers: [],
    fitmentSuggestions: [],
  });
  const [productSubmitting, setProductSubmitting] = useState(false);
  const [productFormError, setProductFormError] = useState<string | null>(null);
  const [apiCustomers, setApiCustomers] = useState<UiContact[]>([]);
  const [apiCustomersPagination, setApiCustomersPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [apiCustomersPage, setApiCustomersPage] = useState(1);
  const [apiCustomersIncludeInactive, setApiCustomersIncludeInactive] = useState(false);
  const [apiCustomersLoading, setApiCustomersLoading] = useState(false);
  const [apiCustomersError, setApiCustomersError] = useState<string | null>(null);
  const [apiSuppliers, setApiSuppliers] = useState<UiContact[]>([]);
  const [apiSuppliersPagination, setApiSuppliersPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [apiSuppliersPage, setApiSuppliersPage] = useState(1);
  const [apiSuppliersIncludeInactive, setApiSuppliersIncludeInactive] = useState(false);
  const [apiSuppliersLoading, setApiSuppliersLoading] = useState(false);
  const [apiSuppliersError, setApiSuppliersError] = useState<string | null>(null);
  const [contactSubmitting, setContactSubmitting] = useState(false);
  const [contactFormError, setContactFormError] = useState<string | null>(null);
  const [apiInventory, setApiInventory] = useState<UiInventoryItem[]>([]);
  const [apiInventorySummary, setApiInventorySummary] = useState<InventorySummaryDto>({
    total_active_items: 0,
    low_stock_count: 0,
    out_of_stock_count: 0,
  });
  const [apiInventoryPagination, setApiInventoryPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [apiInventoryPage, setApiInventoryPage] = useState(1);
  const [apiInventoryLoading, setApiInventoryLoading] = useState(false);
  const [apiInventoryError, setApiInventoryError] = useState<string | null>(null);
  const [apiMovements, setApiMovements] = useState<UiStockMovement[]>([]);
  const [apiMovementsPagination, setApiMovementsPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 10,
    total: 0,
    pages: 0,
  });
  const [apiMovementsPage, setApiMovementsPage] = useState(1);
  const [apiMovementsKindFilter, setApiMovementsKindFilter] = useState<'' | MovementKind>('');
  const [apiMovementsLoading, setApiMovementsLoading] = useState(false);
  const [apiMovementsError, setApiMovementsError] = useState<string | null>(null);
  const [adjustReason, setAdjustReason] = useState('Manual Inventory Adjustment');
  const [adjustSubmitting, setAdjustSubmitting] = useState(false);
  const [adjustError, setAdjustError] = useState<string | null>(null);
  const [adjustSearch, setAdjustSearch] = useState('');
  const [adjustSearchResults, setAdjustSearchResults] = useState<UiInventoryItem[]>([]);
  const [adjustSearchLoading, setAdjustSearchLoading] = useState(false);
  const [adjustSearchError, setAdjustSearchError] = useState<string | null>(null);
  const [apiPurchases, setApiPurchases] = useState<UiPurchase[]>([]);
  const [apiPurchasesPagination, setApiPurchasesPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [apiPurchasesPage, setApiPurchasesPage] = useState(1);
  const [apiPurchasesLoading, setApiPurchasesLoading] = useState(false);
  const [apiPurchasesError, setApiPurchasesError] = useState<string | null>(null);
  const [purchaseSupplierFilter, setPurchaseSupplierFilter] = useState('');
  const [selectedApiPurchase, setSelectedApiPurchase] = useState<UiPurchase | null>(null);
  const [purchaseDetailLoading, setPurchaseDetailLoading] = useState(false);
  const [purchaseDetailError, setPurchaseDetailError] = useState<string | null>(null);
  const [purchaseFormSupplierId, setPurchaseFormSupplierId] = useState('');
  const [purchaseFormLines, setPurchaseFormLines] = useState<PurchaseDraftLine[]>([{ productId: '', quantity: 1 }]);
  const [purchaseFormSubmitting, setPurchaseFormSubmitting] = useState(false);
  const [purchaseFormError, setPurchaseFormError] = useState<string | null>(null);
  const [purchaseFilterSuppliers, setPurchaseFilterSuppliers] = useState<UiContact[]>([]);
  const [purchaseFilterSupplierQuery, setPurchaseFilterSupplierQuery] = useState('');
  const [purchaseFilterSupplierPagination, setPurchaseFilterSupplierPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [purchaseFilterSupplierLoading, setPurchaseFilterSupplierLoading] = useState(false);
  const [purchaseFilterSupplierError, setPurchaseFilterSupplierError] = useState<string | null>(null);
  const [purchaseFilterSelectedSupplierCache, setPurchaseFilterSelectedSupplierCache] = useState<UiContact | null>(null);
  const [purchaseFormSuppliers, setPurchaseFormSuppliers] = useState<UiContact[]>([]);
  const [purchaseFormProducts, setPurchaseFormProducts] = useState<Product[]>([]);
  const [purchaseSupplierQuery, setPurchaseSupplierQuery] = useState('');
  const [purchaseSupplierPagination, setPurchaseSupplierPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [purchaseSupplierSearchLoading, setPurchaseSupplierSearchLoading] = useState(false);
  const [purchaseSupplierSearchError, setPurchaseSupplierSearchError] = useState<string | null>(null);
  const [purchaseSelectedSupplierCache, setPurchaseSelectedSupplierCache] = useState<UiContact | null>(null);
  const [purchaseProductQuery, setPurchaseProductQuery] = useState('');
  const [purchaseProductPagination, setPurchaseProductPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [purchaseProductSearchLoading, setPurchaseProductSearchLoading] = useState(false);
  const [purchaseProductSearchError, setPurchaseProductSearchError] = useState<string | null>(null);
  const [purchaseSelectedProductsMap, setPurchaseSelectedProductsMap] = useState<Record<string, Product>>({});
  const [posProducts, setPosProducts] = useState<Product[]>([]);
  const [posProductsPagination, setPosProductsPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 12,
    total: 0,
    pages: 0,
  });
  const [posProductsPage, setPosProductsPage] = useState(1);
  const [posProductsLoading, setPosProductsLoading] = useState(false);
  const [posProductsError, setPosProductsError] = useState<string | null>(null);
  const [posCustomerMode, setPosCustomerMode] = useState<'walkin' | 'registered'>('walkin');
  const [posSelectedCustomerId, setPosSelectedCustomerId] = useState('');
  const [posSelectedCustomerCache, setPosSelectedCustomerCache] = useState<UiContact | null>(null);
  const [posCustomerQuery, setPosCustomerQuery] = useState('');
  const [posCustomers, setPosCustomers] = useState<UiContact[]>([]);
  const [posCustomersPagination, setPosCustomersPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [posCustomersLoading, setPosCustomersLoading] = useState(false);
  const [posCustomersError, setPosCustomersError] = useState<string | null>(null);
  const [invoiceSubmitting, setInvoiceSubmitting] = useState(false);
  const [posCheckoutError, setPosCheckoutError] = useState<string | null>(null);
  const [posAmbiguousFailure, setPosAmbiguousFailure] = useState(false);
  const [lastCreatedInvoice, setLastCreatedInvoice] = useState<UiInvoice | null>(null);
  const [posCombinedEnabled, setPosCombinedEnabled] = useState(false);
  const [posOpenCustomerInvoices, setPosOpenCustomerInvoices] = useState<UiInvoice[]>([]);
  const [posOpenInvoicesLoading, setPosOpenInvoicesLoading] = useState(false);
  const [posOpenInvoicesError, setPosOpenInvoicesError] = useState<string | null>(null);
  const posOpenInvoicesSeqRef = useRef(0);
  const [posOldAllocations, setPosOldAllocations] = useState<Record<string, string>>({});
  const [posNewInvoiceAllocInput, setPosNewInvoiceAllocInput] = useState('');
  const [posCombinedAutoMode, setPosCombinedAutoMode] = useState(true);
  const [posPendingCombinedAttempts, setPosPendingCombinedAttempts] = useState<
    Record<string, StoredCombinedCheckoutAttempt>
  >({});
  const posPendingCombinedAttemptsRef = useRef(posPendingCombinedAttempts);
  posPendingCombinedAttemptsRef.current = posPendingCombinedAttempts;
  const [posCombinedStorageError, setPosCombinedStorageError] = useState<string | null>(null);
  const [posCombinedReconcileNotice, setPosCombinedReconcileNotice] = useState<string | null>(null);
  const [posCombinedReconciling, setPosCombinedReconciling] = useState(false);
  const [lastCombinedCheckoutResult, setLastCombinedCheckoutResult] =
    useState<UiCombinedCheckoutResult | null>(null);
  const [apiInvoices, setApiInvoices] = useState<UiInvoice[]>([]);
  const [apiInvoicesPagination, setApiInvoicesPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [apiInvoicesPage, setApiInvoicesPage] = useState(1);
  const [apiInvoicesLoading, setApiInvoicesLoading] = useState(false);
  const [apiInvoicesError, setApiInvoicesError] = useState<string | null>(null);
  const [invoicePaymentStatusFilter, setInvoicePaymentStatusFilter] = useState<'' | InvoicePaymentStatus>('');
  const [invoiceReturnStatusFilter, setInvoiceReturnStatusFilter] = useState<'' | InvoiceReturnStatus>('');
  const [invoiceDateFromFilter, setInvoiceDateFromFilter] = useState('');
  const [invoiceDateToFilter, setInvoiceDateToFilter] = useState('');
  const [apiSelectedInvoice, setApiSelectedInvoice] = useState<UiInvoice | null>(null);
  const [apiInvoiceDetailLoading, setApiInvoiceDetailLoading] = useState(false);
  const [apiInvoiceDetailError, setApiInvoiceDetailError] = useState<string | null>(null);
  const [apiInvoiceReturnsHistory, setApiInvoiceReturnsHistory] = useState<UiInvoiceReturn[]>([]);
  const [apiReturnFormOpen, setApiReturnFormOpen] = useState(false);
  const [apiReturnMode, setApiReturnMode] = useState<'full' | 'partial'>('full');
  const [apiReturnQtyMap, setApiReturnQtyMap] = useState<Record<string, number>>({});
  const [apiReturnRestock, setApiReturnRestock] = useState(true);
  const [apiReturnNotes, setApiReturnNotes] = useState('');
  const [apiReturnSubmitting, setApiReturnSubmitting] = useState(false);
  const [apiReturnError, setApiReturnError] = useState<string | null>(null);
  const [apiReturnAmbiguousFailure, setApiReturnAmbiguousFailure] = useState(false);
  const [apiLastCreatedReturn, setApiLastCreatedReturn] = useState<UiInvoiceReturn | null>(null);
  const [apiReturns, setApiReturns] = useState<UiInvoiceReturn[]>([]);
  const [apiReturnsPagination, setApiReturnsPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [apiReturnsPage, setApiReturnsPage] = useState(1);
  const [apiReturnsLoading, setApiReturnsLoading] = useState(false);
  const [apiReturnsError, setApiReturnsError] = useState<string | null>(null);
  const [returnTypeFilter, setReturnTypeFilter] = useState<'' | 'full' | 'partial'>('');
  const [returnDateFromFilter, setReturnDateFromFilter] = useState('');
  const [returnDateToFilter, setReturnDateToFilter] = useState('');
  const [apiSelectedReturn, setApiSelectedReturn] = useState<UiInvoiceReturn | null>(null);
  const [apiReturnDetailInvoice, setApiReturnDetailInvoice] = useState<UiInvoice | null>(null);
  const [apiReturnDetailLoading, setApiReturnDetailLoading] = useState(false);
  const [apiReturnDetailError, setApiReturnDetailError] = useState<string | null>(null);
  const [apiDashboard, setApiDashboard] = useState<DashboardSummaryDto | null>(null);
  const [apiDashboardPeriod, setApiDashboardPeriod] = useState<DashboardPeriod>('today');
  const [apiDashboardLoading, setApiDashboardLoading] = useState(false);
  const [apiDashboardError, setApiDashboardError] = useState<string | null>(null);
  const [apiPeriodReport, setApiPeriodReport] = useState<PeriodReportResponse | null>(null);
  const [apiReportPage, setApiReportPage] = useState(1);
  const [apiReportLoading, setApiReportLoading] = useState(false);
  const [apiReportError, setApiReportError] = useState<string | null>(null);
  const [apiExportingType, setApiExportingType] = useState<ReportExportType | null>(null);
  const [apiExportError, setApiExportError] = useState<string | null>(null);
  const [apiArchives, setApiArchives] = useState<SixMonthArchiveDto[]>([]);
  const [apiPendingArchives, setApiPendingArchives] = useState<PendingArchivePeriodDto[]>([]);
  const [apiArchivesPagination, setApiArchivesPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [apiArchivesPage, setApiArchivesPage] = useState(1);
  const [apiArchivesLoading, setApiArchivesLoading] = useState(false);
  const [apiArchivesError, setApiArchivesError] = useState<string | null>(null);
  const [apiSelectedArchive, setApiSelectedArchive] = useState<SixMonthArchiveDto | null>(null);
  const [apiArchiveDetailLoading, setApiArchiveDetailLoading] = useState(false);
  const [apiArchiveDetailError, setApiArchiveDetailError] = useState<string | null>(null);
  const [apiArchiveTargetReport, setApiArchiveTargetReport] = useState<PeriodReportResponse | null>(null);
  const [apiArchiveTargetLoading, setApiArchiveTargetLoading] = useState(false);
  const [apiArchiveTargetError, setApiArchiveTargetError] = useState<string | null>(null);
  const [apiArchiveSubmitting, setApiArchiveSubmitting] = useState(false);
  const [apiArchiveCreateError, setApiArchiveCreateError] = useState<string | null>(null);
  const [apiArchiveCreateAmbiguous, setApiArchiveCreateAmbiguous] = useState(false);
  const [supplierHistoryItems, setSupplierHistoryItems] = useState<UiPurchase[]>([]);
  const [supplierHistoryLoading, setSupplierHistoryLoading] = useState(false);
  const [supplierHistoryError, setSupplierHistoryError] = useState<string | null>(null);
  const supplierHistorySeqRef = useRef(0);
  const [customerLedgerInvoices, setCustomerLedgerInvoices] = useState<UiInvoice[]>([]);
  const [customerLedgerLoading, setCustomerLedgerLoading] = useState(false);
  const [customerLedgerError, setCustomerLedgerError] = useState<string | null>(null);
  const customerLedgerSeqRef = useRef(0);
  const [customerPayments, setCustomerPayments] = useState<UiCustomerPayment[]>([]);
  const [customerPaymentsPagination, setCustomerPaymentsPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 10,
    total: 0,
    pages: 0,
  });
  const [customerPaymentsPage, setCustomerPaymentsPage] = useState(1);
  const [customerPaymentsLoading, setCustomerPaymentsLoading] = useState(false);
  const [customerPaymentsError, setCustomerPaymentsError] = useState<string | null>(null);
  const customerPaymentsSeqRef = useRef(0);
  const [paymentModalCustomer, setPaymentModalCustomer] = useState<{
    id: string;
    name: string;
    phone: string;
    balance: number;
  } | null>(null);
  const [paymentReceipt, setPaymentReceipt] = useState<{
    payment: UiCustomerPayment;
    customer: { name: string; phone?: string };
    remainingBalance: string | number;
  } | null>(null);
  const [ambiguousPaymentAttempts, setAmbiguousPaymentAttempts] = useState<
    Record<string, AmbiguousPaymentAttempt>
  >({});
  const [paymentStorageError, setPaymentStorageError] = useState<string | null>(null);

  useEffect(() => {
    if (!authUser?.id || !authShop?.id) {
      setAmbiguousPaymentAttempts({});
      setPaymentStorageError(null);
      return;
    }
    const loaded = loadScopedPendingPaymentAttempts(authUser.id, authShop.id);
    setAmbiguousPaymentAttempts(loaded.attempts);
    setPaymentStorageError(loaded.storageAvailable ? null : loaded.error);
    const loadedCombined = loadScopedCombinedCheckoutAttempts(authUser.id, authShop.id);
    setPosPendingCombinedAttempts(loadedCombined.attempts);
    setPosCombinedStorageError(loadedCombined.storageAvailable ? null : loadedCombined.error);
  }, [authUser?.id, authShop?.id]);
  const [productsCsvExporting, setProductsCsvExporting] = useState(false);
  const [apiArchiveDownloadingId, setApiArchiveDownloadingId] = useState<number | null>(null);
  const [apiArchiveDownloadError, setApiArchiveDownloadError] = useState<string | null>(null);
  const [apiActivities, setApiActivities] = useState<ActivityLogDto[]>([]);
  const [apiActivitiesPagination, setApiActivitiesPagination] = useState<PaginationMeta>({
    page: 1,
    per_page: 20,
    total: 0,
    pages: 0,
  });
  const [apiActivitiesPage, setApiActivitiesPage] = useState(1);
  const [apiActivitiesLoading, setApiActivitiesLoading] = useState(false);
  const [apiActivitiesError, setApiActivitiesError] = useState<string | null>(null);
  const [activityEventTypeFilter, setActivityEventTypeFilter] = useState('');
  const [activityEntityTypeFilter, setActivityEntityTypeFilter] = useState('');
  const [activityActorRoleFilter, setActivityActorRoleFilter] = useState('');
  const [apiSelectedActivity, setApiSelectedActivity] = useState<ActivityLogDto | null>(null);
  const [apiActivityDetailLoading, setApiActivityDetailLoading] = useState(false);
  const [apiActivityDetailError, setApiActivityDetailError] = useState<string | null>(null);
  const [activityTypeFilter, setActivityTypeFilter] = useState('All types');
  const [activityUserFilter, setActivityUserFilter] = useState('All users');
  const [activityFromDate, setActivityFromDate] = useState('');
  const [activityToDate, setActivityToDate] = useState('');
  const [selectedActivity, setSelectedActivity] = useState<Movement | null>(null);
  const [apiStaff, setApiStaff] = useState<StaffMemberDto[]>([]);
  const [apiInvitations, setApiInvitations] = useState<StaffInvitationDto[]>([]);
  const [apiStaffLoading, setApiStaffLoading] = useState(false);
  const [apiStaffError, setApiStaffError] = useState<string | null>(null);
  const [staffStatusFilter, setStaffStatusFilter] = useState<'all' | 'active' | 'inactive'>('all');
  const [staffRoleFilter, setStaffRoleFilter] = useState<'all' | BackendRole>('all');
  const [invitationStatusFilter, setInvitationStatusFilter] = useState<
    'all' | 'pending' | 'accepted' | 'revoked' | 'expired'
  >('all');
  const [apiSelectedStaff, setApiSelectedStaff] = useState<StaffMemberDto | null>(null);
  const [apiStaffDetailLoading, setApiStaffDetailLoading] = useState(false);
  const [apiStaffDetailError, setApiStaffDetailError] = useState<string | null>(null);
  const [inviteFullName, setInviteFullName] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<Exclude<BackendRole, 'Shop Owner'>>('Billing Staff');
  const [inviteSubmitting, setInviteSubmitting] = useState(false);
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [inviteAmbiguous, setInviteAmbiguous] = useState(false);
  const [resendInFlightId, setResendInFlightId] = useState<number | null>(null);
  const [revokeInFlightId, setRevokeInFlightId] = useState<number | null>(null);
  const [revokeConfirmTarget, setRevokeConfirmTarget] = useState<StaffInvitationDto | null>(null);
  const [staffActionError, setStaffActionError] = useState<string | null>(null);
  const [staffEditTarget, setStaffEditTarget] = useState<StaffMemberDto | null>(null);
  const [staffEditMode, setStaffEditMode] = useState<'role' | 'status'>('role');
  const [staffEditNextRole, setStaffEditNextRole] =
    useState<Exclude<BackendRole, 'Shop Owner'>>('Billing Staff');
  const [staffEditNextActive, setStaffEditNextActive] = useState(true);
  const [staffEditSubmitting, setStaffEditSubmitting] = useState(false);
  const [staffEditError, setStaffEditError] = useState<string | null>(null);

  const scanRef = useRef<HTMLInputElement>(null);
  const purchaseSubmittingRef = useRef(false);
  const returnSubmittingRef = useRef(false);
  const lookupInFlightRef = useRef<string | null>(null);
  const adjustSubmittingRef = useRef(false);
  const adjustSearchSeqRef = useRef(0);
  const purchaseSupplierSeqRef = useRef(0);
  const purchaseProductSeqRef = useRef(0);
  const purchaseFilterSupplierSeqRef = useRef(0);
  const posProductSeqRef = useRef(0);
  const posCustomerSeqRef = useRef(0);
  const invoiceSubmittingRef = useRef(false);
  const apiInvoicesSeqRef = useRef(0);
  const apiInvoiceDetailSeqRef = useRef(0);
  const apiReturnsSeqRef = useRef(0);
  const apiReturnDetailSeqRef = useRef(0);
  const apiReturnSubmittingRef = useRef(false);
  const apiDashboardSeqRef = useRef(0);
  const apiReportSeqRef = useRef(0);
  const apiExportSubmittingRef = useRef(false);
  const apiArchivesSeqRef = useRef(0);
  const apiArchiveDetailSeqRef = useRef(0);
  const apiArchiveSubmittingRef = useRef(false);
  const apiArchiveDownloadRef = useRef(false);
  const apiStaffSeqRef = useRef(0);
  const apiStaffDetailSeqRef = useRef(0);
  const inviteSubmittingRef = useRef(false);
  const staffEditSubmittingRef = useRef(false);
  const resendInFlightRef = useRef<number | null>(null);
  const revokeInFlightRef = useRef<number | null>(null);
  const apiActivitiesSeqRef = useRef(0);
  const apiActivityDetailSeqRef = useRef(0);

  const admin = role === 'Admin / Owner';
  const canBill = role !== 'Viewer';

  const allowed = navigation.filter(([name]) =>
    admin
      ? true
      : role === 'Billing Staff'
      ? ['Billing / POS', 'Products', 'Vehicle Compatibility', 'Customers', 'Invoices', 'Returns'].includes(name)
      : ['Dashboard', 'Products', 'Inventory', 'Vehicle Compatibility', 'Reports'].includes(name)
  );

  const products = store.products.filter(p => p.active);
  const low = products.filter(p => p.stock > 0 && p.stock <= p.minimum);
  const empty = products.filter(p => p.stock === 0);

  const today = new Date().toDateString();
  const todayInvoices = store.invoices.filter(i => new Date(i.date).toDateString() === today && !i.returned);

  const parseLocalDayBoundary = (value: string, endOfDay: boolean): Date | null => {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value.trim());
    if (!match) return null;
    const year = Number(match[1]);
    const month = Number(match[2]);
    const day = Number(match[3]);
    const dt = endOfDay
      ? new Date(year, month - 1, day, 23, 59, 59, 999)
      : new Date(year, month - 1, day, 0, 0, 0, 0);
    if (
      Number.isNaN(dt.getTime()) ||
      dt.getFullYear() !== year ||
      dt.getMonth() !== month - 1 ||
      dt.getDate() !== day
    ) {
      return null;
    }
    return dt;
  };

  const visibleInvoices = store.invoices
    .filter(i => {
      const date = new Date(i.date);
      const start = new Date();
      start.setHours(0, 0, 0, 0);

      if (period === 'Today') return date >= start;
      if (period === 'Yesterday') {
        const end = new Date(start);
        start.setDate(start.getDate() - 1);
        return date >= start && date < end;
      }
      if (period === 'This week') {
        start.setDate(start.getDate() - 6);
        return date >= start;
      }
      if (period === 'This month') {
        start.setDate(1);
        return date >= start;
      }
      if (period === 'Custom range') {
        const fromBoundary = parseLocalDayBoundary(range.from, false);
        const toBoundary = parseLocalDayBoundary(range.to, true);
        if (!fromBoundary || !toBoundary || Number.isNaN(date.getTime())) return false;
        return date >= fromBoundary && date <= toBoundary;
      }
      return date >= start;
    })
    .filter(i => !i.returned);

  const totals = billingService.calculate(cart, discount);

  const availableSixMonths = getAvailableSixMonthPeriods(store);
  const pendingArchivePeriods = admin ? getPendingArchivePeriods(store) : [];
  const buildCustomReportingPeriod = (fromStr: string, toStr: string, keyPrefix: string, customLabel?: string) => {
    const [startStr, endStr] = fromStr <= toStr ? [fromStr, toStr] : [toStr, fromStr];
    const [fy, fm, fd] = startStr.split('-').map(Number);
    const [ty, tm, td] = endStr.split('-').map(Number);
    const now = new Date();
    const start = new Date(fy || now.getFullYear(), (fm || now.getMonth() + 1) - 1, fd || now.getDate(), 0, 0, 0, 0);
    const end = new Date(ty || now.getFullYear(), (tm || now.getMonth() + 1) - 1, td || now.getDate(), 23, 59, 59, 999);
    return {
      key: `${keyPrefix}_${toLocalDateInput(start)}_${toLocalDateInput(end)}`,
      label: customLabel || `${dateLabel(start.toISOString())} – ${dateLabel(end.toISOString())}`,
      scope: 'daily' as ReportScope,
      startDate: start.toISOString(),
      endDate: end.toISOString(),
      isCompleted: now.getTime() > end.getTime(),
    };
  };
  const activeReportPeriod = (() => {
    if (reportDatePreset === 'this_week') {
      const end = new Date();
      const start = new Date(end.getFullYear(), end.getMonth(), end.getDate() - 6);
      return buildCustomReportingPeriod(toLocalDateInput(start), toLocalDateInput(end), 'this_week', 'This Week (Last 7 Days)');
    }
    if (reportDatePreset === 'this_year') {
      const y = new Date().getFullYear();
      return buildCustomReportingPeriod(`${y}-01-01`, `${y}-12-31`, 'this_year', `Year ${y}`);
    }
    if (reportDatePreset === 'custom') {
      return buildCustomReportingPeriod(reportCustomRange.from, reportCustomRange.to, 'custom');
    }
    return reportScope === 'daily'
      ? buildDailyPeriod(reportDate)
      : reportScope === 'monthly'
      ? buildMonthlyPeriod(reportMonth)
      : buildSixMonthPeriod(sixMonthKey);
  })();

  const notify = (message: string) => setToast(message);
  const update = (fn: (s: Store) => Store) => setStore(s => fn(s));
  const log = (s: Store, product: string, quantity: number, reason: string, productId?: string) => [
    {
      id: `MOV-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
      date: new Date().toISOString(),
      product,
      ...(productId ? { productId } : {}),
      quantity,
      reason,
      user: actorName,
    },
    ...s.movements,
  ];

  useEffect(() => {
    if (toast) {
      const t = setTimeout(() => setToast(''), 4000);
      return () => clearTimeout(t);
    }
  }, [toast]);

  useEffect(() => {
    setSearch('');
    setCategory('All categories');
    setStockFilter('All stock');
    setVehicle('All manufacturers');
    setModel('');
    setPurchaseDateFilter('');
    setPurchaseSupplierFilter('');
    setPurchaseFilterSupplierQuery('');
    setPurchaseFilterSelectedSupplierCache(null);
    setPurchaseFilterSupplierError(null);
    setSelectedPurchase(null);
    setSelectedApiPurchase(null);
    setPurchaseFormError(null);
    setPurchaseDetailError(null);
    setInvoiceDateFilter('');
    setInvoiceMethodFilter('All methods');
    setInvoiceStatusFilter('All statuses');
    setInvoicePaymentStatusFilter('');
    setInvoiceReturnStatusFilter('');
    setInvoiceDateFromFilter('');
    setInvoiceDateToFilter('');
    setApiInvoicesPage(1);
    setApiInvoicesError(null);
    setApiSelectedInvoice(null);
    setApiInvoiceDetailError(null);
    setReturnDateFilter('');
    setReturnStatusFilter('All invoices');
    setReturnTypeFilter('');
    setReturnDateFromFilter('');
    setReturnDateToFilter('');
    setApiReturnsPage(1);
    setApiReturnsError(null);
    setApiSelectedReturn(null);
    setApiReturnDetailInvoice(null);
    setApiReturnDetailError(null);
    setApiReturnFormOpen(false);
    setApiReturnError(null);
    setApiReturnAmbiguousFailure(false);
    setApiLastCreatedReturn(null);
    setApiDashboardError(null);
    setApiReportError(null);
    setApiExportError(null);
    setApiReportPage(1);
    setArchiveSearch('');
    setArchiveYearFilter('All years');
    setArchiveSort('newest');
    setApiArchivesPage(1);
    setApiArchivesError(null);
    setApiSelectedArchive(null);
    setApiArchiveDetailError(null);
    setApiArchiveCreateError(null);
    setApiArchiveCreateAmbiguous(false);
    setApiArchiveDownloadError(null);
    setActivityTypeFilter('All types');
    setActivityUserFilter('All users');
    setActivityEventTypeFilter('');
    setActivityEntityTypeFilter('');
    setActivityActorRoleFilter('');
    setActivityFromDate('');
    setActivityToDate('');
    setApiActivitiesPage(1);
    setApiActivitiesError(null);
    setSelectedActivity(null);
    setApiSelectedActivity(null);
    setApiActivityDetailError(null);
    setStaffStatusFilter('all');
    setStaffRoleFilter('all');
    setInvitationStatusFilter('all');
    setStaffActionError(null);
    setEditingStaffIndex(null);
    setProductFormError(null);
    setContactFormError(null);
    setAdjustError(null);
    setApiProductsPage(1);
    setApiCustomersPage(1);
    setApiSuppliersPage(1);
    setApiInventoryPage(1);
    setApiMovementsPage(1);
    setApiPurchasesPage(1);
    setPosProductsPage(1);
    setPosCustomerQuery('');
    setPosCustomersError(null);
    if (page === 'Settings' && shopProfile) {
      setShopForm({
        name: shopProfile.name,
        gstin: shopProfile.gstin ?? '',
        phone: shopProfile.phone ?? '',
        address: shopProfile.address ?? '',
        maxBillingStaffDiscountPercent: String(shopProfile.max_billing_staff_discount_percent ?? 15),
      });
    }
    setUnknown(false);
    setMobileNav(false);
    if (page === 'Billing / POS' || page === 'Barcode Stock Manager') {
      setTimeout(() => scanRef.current?.focus(), 100);
    }
  }, [page, shopProfile]);

  const loadShopProfile = useCallback(async () => {
    setShopLoading(true);
    setShopError(null);
    try {
      const res = await shopApi.getProfile();
      setShopProfile(res.shop);
      setShopForm({
        name: res.shop.name,
        gstin: res.shop.gstin ?? '',
        phone: res.shop.phone ?? '',
        address: res.shop.address ?? '',
        maxBillingStaffDiscountPercent: String(res.shop.max_billing_staff_discount_percent ?? 15),
      });
    } catch (err) {
      setShopError(formatAuthError(err, 'Unable to load shop profile.'));
    } finally {
      setShopLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadShopProfile();
  }, [loadShopProfile]);

  const loadApiProducts = useCallback(async () => {
    if (page !== 'Products' && page !== 'Vehicle Compatibility') return;
    setApiProductsLoading(true);
    setApiProductsError(null);
    try {
      const res = await productsApi.list({
        page: apiProductsPage,
        per_page: 20,
        q: search.trim() || undefined,
        category: category !== 'All categories' ? category : undefined,
        stock_status: mapStockFilterToApi(stockFilter) || undefined,
        vehicle_make:
          page === 'Vehicle Compatibility' && vehicle !== 'All manufacturers' ? vehicle : undefined,
        vehicle_model: page === 'Vehicle Compatibility' && model.trim() ? model.trim() : undefined,
      });
      setApiProducts(res.items.map(mapProductDtoToUi));
      setApiProductsPagination(res.pagination);
    } catch (err) {
      setApiProducts([]);
      setApiProductsError(formatAuthError(err, 'Unable to load products from server.'));
    } finally {
      setApiProductsLoading(false);
    }
  }, [page, apiProductsPage, search, category, stockFilter, vehicle, model]);

  useEffect(() => {
    setApiProductsPage(1);
  }, [search, category, stockFilter, vehicle, model]);

  useEffect(() => {
    void loadApiProducts();
  }, [loadApiProducts]);

  const loadCatalogueOptions = useCallback(async () => {
    if (page !== 'Products' && page !== 'Vehicle Compatibility' && page !== 'Inventory' && page !== 'Billing / POS') return;
    try {
      const opts = await fetchBoundedCatalogueOptions(
        (optPage, optPerPage) => productsApi.list({ page: optPage, per_page: optPerPage }),
        5
      );
      setCatalogueOptions(opts);
    } catch {
      // Fallback gracefully to currently loaded apiProducts options if options fetch fails.
    }
  }, [page]);

  useEffect(() => {
    void loadCatalogueOptions();
  }, [loadCatalogueOptions]);

  const loadApiCustomers = useCallback(async () => {
    if (page !== 'Customers') return;
    setApiCustomersLoading(true);
    setApiCustomersError(null);
    try {
      const res = await customersApi.list({
        page: apiCustomersPage,
        per_page: 20,
        q: search.trim() || undefined,
        include_inactive: apiCustomersIncludeInactive || undefined,
      });
      setApiCustomers(res.items.map(mapContactDtoToUi));
      setApiCustomersPagination(res.pagination);
    } catch (err) {
      setApiCustomers([]);
      setApiCustomersError(formatAuthError(err, 'Unable to load customers from server.'));
    } finally {
      setApiCustomersLoading(false);
    }
  }, [page, apiCustomersPage, search, apiCustomersIncludeInactive]);

  useEffect(() => {
    setApiCustomersPage(1);
  }, [search, apiCustomersIncludeInactive]);

  useEffect(() => {
    void loadApiCustomers();
  }, [loadApiCustomers]);

  const loadApiSuppliers = useCallback(async () => {
    if (page !== 'Suppliers') return;
    setApiSuppliersLoading(true);
    setApiSuppliersError(null);
    try {
      const res = await suppliersApi.list({
        page: apiSuppliersPage,
        per_page: 20,
        q: search.trim() || undefined,
        include_inactive: apiSuppliersIncludeInactive || undefined,
      });
      setApiSuppliers(res.items.map(mapContactDtoToUi));
      setApiSuppliersPagination(res.pagination);
    } catch (err) {
      setApiSuppliers([]);
      setApiSuppliersError(formatAuthError(err, 'Unable to load suppliers from server.'));
    } finally {
      setApiSuppliersLoading(false);
    }
  }, [page, apiSuppliersPage, search, apiSuppliersIncludeInactive]);

  useEffect(() => {
    setApiSuppliersPage(1);
  }, [search, apiSuppliersIncludeInactive]);

  useEffect(() => {
    void loadApiSuppliers();
  }, [loadApiSuppliers]);

  const loadApiInventory = useCallback(async () => {
    if ((page !== 'Inventory' && !(page === 'Settings' && settingsTab === 'inventory')) || role === 'Billing Staff') return;
    setApiInventoryLoading(true);
    setApiInventoryError(null);
    try {
      const res = await inventoryApi.list({
        page: apiInventoryPage,
        per_page: 20,
        q: search.trim() || undefined,
        category: category !== 'All categories' ? category : undefined,
        stock_status: mapStockFilterToApi(stockFilter) || undefined,
      });
      setApiInventory(res.items.map(mapInventoryItemDtoToUi));
      setApiInventorySummary(res.summary);
      setApiInventoryPagination(res.pagination);
    } catch (err) {
      setApiInventory([]);
      setApiInventoryError(formatAuthError(err, 'Unable to load inventory from server.'));
    } finally {
      setApiInventoryLoading(false);
    }
  }, [page, settingsTab, role, apiInventoryPage, search, category, stockFilter]);

  useEffect(() => {
    setApiInventoryPage(1);
  }, [search, category, stockFilter]);

  useEffect(() => {
    void loadApiInventory();
  }, [loadApiInventory]);

  const loadApiMovements = useCallback(async () => {
    if ((page !== 'Inventory' && page !== 'Barcode Stock Manager') || role === 'Billing Staff') return;
    setApiMovementsLoading(true);
    setApiMovementsError(null);
    try {
      const res = await inventoryApi.listMovements({
        page: apiMovementsPage,
        per_page: 10,
        movement_kind: apiMovementsKindFilter || undefined,
      });
      setApiMovements(res.items.map(mapStockMovementDtoToUi));
      setApiMovementsPagination(res.pagination);
    } catch (err) {
      setApiMovements([]);
      setApiMovementsError(formatAuthError(err, 'Unable to load stock movements from server.'));
    } finally {
      setApiMovementsLoading(false);
    }
  }, [page, role, apiMovementsPage, apiMovementsKindFilter]);

  useEffect(() => {
    setApiMovementsPage(1);
  }, [apiMovementsKindFilter]);

  useEffect(() => {
    void loadApiMovements();
  }, [loadApiMovements]);

  const loadApiInvoices = useCallback(async () => {
    if (page !== 'Invoices' || !canBill) {
      apiInvoicesSeqRef.current += 1;
      return;
    }
    const seq = ++apiInvoicesSeqRef.current;
    setApiInvoicesLoading(true);
    setApiInvoicesError(null);
    try {
      const res = await invoicesApi.list({
        page: apiInvoicesPage,
        per_page: 20,
        q: search.trim() || undefined,
        payment_status: invoicePaymentStatusFilter || undefined,
        return_status: invoiceReturnStatusFilter || undefined,
        date_from: invoiceDateFromFilter || undefined,
        date_to: invoiceDateToFilter || undefined,
      });
      if (seq !== apiInvoicesSeqRef.current) return;
      setApiInvoices(res.items.map(mapInvoiceDtoToUi));
      setApiInvoicesPagination(res.pagination);
    } catch (err) {
      if (seq !== apiInvoicesSeqRef.current) return;
      setApiInvoices([]);
      setApiInvoicesError(formatAuthError(err, 'Unable to load invoices from server.'));
    } finally {
      if (seq === apiInvoicesSeqRef.current) {
        setApiInvoicesLoading(false);
      }
    }
  }, [
    page,
    canBill,
    apiInvoicesPage,
    search,
    invoicePaymentStatusFilter,
    invoiceReturnStatusFilter,
    invoiceDateFromFilter,
    invoiceDateToFilter,
  ]);

  useEffect(() => {
    setApiInvoicesPage(1);
  }, [search, invoicePaymentStatusFilter, invoiceReturnStatusFilter, invoiceDateFromFilter, invoiceDateToFilter]);

  useEffect(() => {
    if (page !== 'Invoices' || !canBill) {
      apiInvoicesSeqRef.current += 1;
      return;
    }
    const delay = search.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void loadApiInvoices();
    }, delay);
    return () => clearTimeout(timer);
  }, [page, canBill, search, loadApiInvoices]);

  const loadApiDashboard = useCallback(async () => {
    if (page !== 'Dashboard' || (role !== 'Admin / Owner' && role !== 'Viewer')) {
      apiDashboardSeqRef.current += 1;
      return;
    }
    const seq = ++apiDashboardSeqRef.current;
    setApiDashboardLoading(true);
    setApiDashboardError(null);
    try {
      const res = await dashboardApi.getSummary(apiDashboardPeriod);
      if (seq !== apiDashboardSeqRef.current) return;
      setApiDashboard(res);
    } catch (err) {
      if (seq !== apiDashboardSeqRef.current) return;
      setApiDashboardError(formatAuthError(err, 'Unable to load dashboard summary from server.'));
    } finally {
      if (seq === apiDashboardSeqRef.current) {
        setApiDashboardLoading(false);
      }
    }
  }, [page, role, apiDashboardPeriod]);

  useEffect(() => {
    void loadApiDashboard();
  }, [loadApiDashboard]);

  const getBackendReportQueryParams = useCallback((): Omit<PeriodReportParams, 'page' | 'per_page'> => {
    const now = new Date();
    if (reportDatePreset === 'custom') {
      return {
        scope: 'daily',
        date_from: reportCustomRange.from,
        date_to: reportCustomRange.to,
      };
    }
    if (reportDatePreset === 'this_week') {
      const day = now.getDay();
      const diff = day === 0 ? 6 : day - 1;
      const monday = new Date(now.getFullYear(), now.getMonth(), now.getDate() - diff);
      return {
        scope: 'daily',
        date_from: toLocalDateInput(monday),
        date_to: toLocalDateInput(now),
      };
    }
    if (reportDatePreset === 'this_year') {
      return {
        scope: 'daily',
        date_from: `${now.getFullYear()}-01-01`,
        date_to: toLocalDateInput(now),
      };
    }
    if (reportDatePreset === 'today') {
      return { scope: 'daily', key: toLocalDateInput(now) };
    }
    if (reportDatePreset === 'yesterday') {
      const y = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
      return { scope: 'daily', key: toLocalDateInput(y) };
    }
    if (reportDatePreset === 'this_month') {
      return { scope: 'monthly', key: toLocalMonthInput(now) };
    }
    if (reportDatePreset === 'last_month') {
      const lm = new Date(now.getFullYear(), now.getMonth() - 1, 1);
      return { scope: 'monthly', key: toLocalMonthInput(lm) };
    }
    const scopeDto: ReportScopeDto = reportScope;
    const key =
      scopeDto === 'daily'
        ? reportDate
        : scopeDto === 'monthly'
        ? reportMonth
        : sixMonthKey;
    return { scope: scopeDto, key };
  }, [reportDatePreset, reportScope, reportDate, reportMonth, sixMonthKey, reportCustomRange]);

  const loadApiPeriodReport = useCallback(async () => {
    if (page !== 'Reports' || (role !== 'Admin / Owner' && role !== 'Viewer')) {
      apiReportSeqRef.current += 1;
      return;
    }
    const seq = ++apiReportSeqRef.current;
    setApiReportLoading(true);
    setApiReportError(null);
    try {
      const params = getBackendReportQueryParams();
      const res = await reportsApi.getPeriodReport({
        ...params,
        page: apiReportPage,
        per_page: 25,
      });
      if (seq !== apiReportSeqRef.current) return;
      setApiPeriodReport(res);
    } catch (err) {
      if (seq !== apiReportSeqRef.current) return;
      setApiPeriodReport(null);
      setApiReportError(formatAuthError(err, 'Unable to load period report from server.'));
    } finally {
      if (seq === apiReportSeqRef.current) {
        setApiReportLoading(false);
      }
    }
  }, [page, role, apiReportPage, getBackendReportQueryParams]);

  useEffect(() => {
    setApiReportPage(1);
  }, [reportDatePreset, reportScope, reportDate, reportMonth, sixMonthKey, reportCustomRange]);

  useEffect(() => {
    void loadApiPeriodReport();
  }, [loadApiPeriodReport]);

  async function handleReportCsvExport(exportType: ReportExportType) {
    if (apiExportSubmittingRef.current) return;
    apiExportSubmittingRef.current = true;
    setApiExportingType(exportType);
    setApiExportError(null);
    try {
      const params = getBackendReportQueryParams();
      const result = await reportsApi.exportCsv({
        type: exportType,
        scope: params.scope,
        key: params.key,
        date_from: params.date_from,
        date_to: params.date_to,
      });
      const url = URL.createObjectURL(result.blob);
      try {
        const a = document.createElement('a');
        a.href = url;
        a.download = result.filename || `${exportType}.csv`;
        document.body.appendChild(a);
        a.click();
        a.remove();
      } finally {
        URL.revokeObjectURL(url);
      }
      notify(`Exported ${result.filename || `${exportType}.csv`}.`);
    } catch (err) {
      setApiExportError(formatAuthError(err, `Unable to export ${exportType} CSV.`));
    } finally {
      apiExportSubmittingRef.current = false;
      setApiExportingType(null);
    }
  }

  const loadSupplierPurchaseHistory = useCallback(async (supplierId: number) => {
    if (!Number.isInteger(supplierId) || supplierId < 1 || !admin) {
      setSupplierHistoryItems([]);
      setSupplierHistoryError(null);
      setSupplierHistoryLoading(false);
      return;
    }
    const seq = ++supplierHistorySeqRef.current;
    setSupplierHistoryItems([]);
    setSupplierHistoryLoading(true);
    setSupplierHistoryError(null);
    try {
      const res = await purchasesApi.list({ supplier_id: supplierId, page: 1, per_page: 20 });
      if (seq !== supplierHistorySeqRef.current) return;
      setSupplierHistoryItems(res.items.map(mapPurchaseDtoToUi));
    } catch (err) {
      if (seq !== supplierHistorySeqRef.current) return;
      setSupplierHistoryItems([]);
      setSupplierHistoryError(formatAuthError(err, 'Unable to load supplier purchase history.'));
    } finally {
      if (seq === supplierHistorySeqRef.current) {
        setSupplierHistoryLoading(false);
      }
    }
  }, [admin]);

  const loadCustomerLedgerInvoices = useCallback(async (customerId: number) => {
    if (!Number.isInteger(customerId) || customerId < 1 || !(admin || canBill)) {
      setCustomerLedgerInvoices([]);
      setCustomerLedgerError(null);
      setCustomerLedgerLoading(false);
      return;
    }
    const seq = ++customerLedgerSeqRef.current;
    setCustomerLedgerInvoices([]);
    setCustomerLedgerLoading(true);
    setCustomerLedgerError(null);
    try {
      const res = await invoicesApi.list({ customer_id: customerId, page: 1, per_page: 20 });
      if (seq !== customerLedgerSeqRef.current) return;
      setCustomerLedgerInvoices(res.items.map(mapInvoiceDtoToUi));
    } catch (err) {
      if (seq !== customerLedgerSeqRef.current) return;
      setCustomerLedgerInvoices([]);
      setCustomerLedgerError(formatAuthError(err, 'Unable to load customer invoice history.'));
    } finally {
      if (seq === customerLedgerSeqRef.current) {
        setCustomerLedgerLoading(false);
      }
    }
  }, [admin, canBill]);

  const loadCustomerPayments = useCallback(
    async (customerId: number, targetPage = 1) => {
      if (!Number.isInteger(customerId) || customerId < 1 || !(admin || canBill)) {
        setCustomerPayments([]);
        setCustomerPaymentsPagination({ page: 1, per_page: 10, total: 0, pages: 0 });
        setCustomerPaymentsError(null);
        setCustomerPaymentsLoading(false);
        return;
      }
      const seq = ++customerPaymentsSeqRef.current;
      setCustomerPaymentsLoading(true);
      setCustomerPaymentsError(null);
      setCustomerPaymentsPage(targetPage);
      try {
        const res = await customerPaymentsApi.list(customerId, { page: targetPage, per_page: 10 });
        if (seq !== customerPaymentsSeqRef.current) return;
        setCustomerPayments(res.items.map(mapCustomerPaymentDtoToUi));
        setCustomerPaymentsPagination(res.pagination);
      } catch (err) {
        if (seq !== customerPaymentsSeqRef.current) return;
        setCustomerPayments([]);
        setCustomerPaymentsError(formatAuthError(err, 'Unable to load customer payment history.'));
      } finally {
        if (seq === customerPaymentsSeqRef.current) {
          setCustomerPaymentsLoading(false);
        }
      }
    },
    [admin, canBill]
  );

  function openRecordPaymentForCustomer(c: { id: string; name: string; phone: string; balance: number }) {
    if (!(admin || canBill)) return;
    setPaymentModalCustomer({
      id: c.id,
      name: c.name,
      phone: c.phone,
      balance: c.balance,
    });
  }

  async function exportProductsCsvFromApi(filenamePrefix = page) {
    if (productsCsvExporting) return;
    setProductsCsvExporting(true);
    try {
      const activeItems = await fetchAllActiveProductsForExport(params => productsApi.list(params));
      const rows = formatProductExportRows(activeItems, role !== 'Billing Staff');
      downloadCSV(filenamePrefix, rows);
      notify(`Exported ${activeItems.length} active products from server.`);
    } catch (err) {
      notify(formatAuthError(err, 'Unable to export products CSV.'));
    } finally {
      setProductsCsvExporting(false);
    }
  }

  const loadApiArchives = useCallback(async () => {
    if (page !== 'Reports' || (role !== 'Admin / Owner' && role !== 'Viewer')) {
      apiArchivesSeqRef.current += 1;
      return;
    }
    const seq = ++apiArchivesSeqRef.current;
    setApiArchivesLoading(true);
    setApiArchivesError(null);
    try {
      const res = await archivesApi.list({
        page: apiArchivesPage,
        per_page: 20,
        year: archiveYearFilter === 'All years' ? undefined : archiveYearFilter,
        q: archiveSearch.trim() || undefined,
        sort: archiveSort,
      });
      if (seq !== apiArchivesSeqRef.current) return;
      setApiArchives(res.items);
      setApiPendingArchives(res.pending_periods ?? []);
      setApiArchivesPagination(res.pagination);
    } catch (err) {
      if (seq !== apiArchivesSeqRef.current) return;
      setApiArchives([]);
      setApiArchivesError(formatAuthError(err, 'Unable to load archives from server.'));
    } finally {
      if (seq === apiArchivesSeqRef.current) {
        setApiArchivesLoading(false);
      }
    }
  }, [page, role, apiArchivesPage, archiveYearFilter, archiveSearch, archiveSort]);

  useEffect(() => {
    setApiArchivesPage(1);
  }, [archiveYearFilter, archiveSearch, archiveSort]);

  useEffect(() => {
    if (page !== 'Reports' || (role !== 'Admin / Owner' && role !== 'Viewer')) {
      apiArchivesSeqRef.current += 1;
      return;
    }
    const delay = archiveSearch.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void loadApiArchives();
    }, delay);
    return () => clearTimeout(timer);
  }, [page, role, archiveSearch, loadApiArchives]);

  async function openApiArchiveDetail(archiveId: number, initialSummary?: SixMonthArchiveDto | null) {
    const seq = ++apiArchiveDetailSeqRef.current;
    setApiSelectedArchive(initialSummary ?? null);
    setApiArchiveDetailError(null);
    setApiArchiveDownloadError(null);
    setApiArchiveDetailLoading(true);
    setModal('api_archive_view');
    try {
      const res = await archivesApi.getById(archiveId);
      if (seq !== apiArchiveDetailSeqRef.current) return;
      setApiSelectedArchive(res.archive);
    } catch (err) {
      if (seq !== apiArchiveDetailSeqRef.current) return;
      setApiArchiveDetailError(formatAuthError(err, 'Unable to load archive details.'));
    } finally {
      if (seq === apiArchiveDetailSeqRef.current) {
        setApiArchiveDetailLoading(false);
      }
    }
  }

  async function openApiArchiveCreateModal(periodKey: string) {
    if (!admin) return;
    setArchiveTarget(periodKey);
    setArchiveConfirmed(false);
    setArchiveNotes('');
    setApiArchiveCreateError(null);
    setApiArchiveCreateAmbiguous(false);
    setApiArchiveTargetReport(null);
    setApiArchiveTargetError(null);
    setApiArchiveTargetLoading(true);
    setModal('api_archive_create');
    try {
      const res = await reportsApi.getPeriodReport({
        scope: 'six_month',
        key: periodKey,
        page: 1,
        per_page: 25,
      });
      setApiArchiveTargetReport(res);
    } catch (err) {
      setApiArchiveTargetError(formatAuthError(err, 'Unable to load period summary for archive review.'));
    } finally {
      setApiArchiveTargetLoading(false);
    }
  }

  async function submitApiArchive() {
    if (!admin || !archiveTarget || apiArchiveSubmittingRef.current) return;
    if (!archiveConfirmed) {
      setApiArchiveCreateAmbiguous(false);
      setApiArchiveCreateError('Please confirm that you have reviewed the six-month summary before archiving.');
      return;
    }

    apiArchiveSubmittingRef.current = true;
    setApiArchiveSubmitting(true);
    setApiArchiveCreateError(null);
    setApiArchiveCreateAmbiguous(false);

    try {
      const res = await archivesApi.create({
        period_key: archiveTarget,
        confirm_review: true,
        notes: archiveNotes.trim() || null,
      });
      setApiSelectedArchive(res.archive);
      setApiArchiveDetailError(null);
      setApiArchiveDetailLoading(false);
      setModal('api_archive_view');
      await Promise.all([loadApiArchives(), loadApiPeriodReport()]);
      notify(`Archived ${res.archive.period_label}. Original records remain intact.`);
    } catch (err) {
      if (err instanceof ApiError) {
        setApiArchiveCreateAmbiguous(false);
        setApiArchiveCreateError(formatAuthError(err, 'Unable to create archive.'));
      } else {
        setApiArchiveCreateAmbiguous(true);
        setApiArchiveCreateError(
          'Connection issue while creating archive. Please refresh Archived Periods before retrying so a duplicate archive is not submitted.'
        );
      }
    } finally {
      apiArchiveSubmittingRef.current = false;
      setApiArchiveSubmitting(false);
    }
  }

  async function handleArchiveBackupDownload(archiveId: number, fallbackCode?: string) {
    if (apiArchiveDownloadRef.current) return;
    apiArchiveDownloadRef.current = true;
    setApiArchiveDownloadingId(archiveId);
    setApiArchiveDownloadError(null);
    try {
      const result = await archivesApi.downloadBackup(archiveId);
      const url = URL.createObjectURL(result.blob);
      try {
        const a = document.createElement('a');
        a.href = url;
        a.download = result.filename || `${fallbackCode || `archive_${archiveId}`}.json`;
        document.body.appendChild(a);
        a.click();
        a.remove();
      } finally {
        URL.revokeObjectURL(url);
      }
      notify(`Downloaded ${result.filename || `${fallbackCode || archiveId}.json`}.`);
    } catch (err) {
      setApiArchiveDownloadError(formatAuthError(err, 'Unable to download archive backup.'));
    } finally {
      apiArchiveDownloadRef.current = false;
      setApiArchiveDownloadingId(null);
    }
  }

  const loadApiActivities = useCallback(async () => {
    if (page !== 'Activity Logs' || !admin) {
      apiActivitiesSeqRef.current += 1;
      return;
    }
    const seq = ++apiActivitiesSeqRef.current;
    setApiActivitiesLoading(true);
    setApiActivitiesError(null);
    try {
      const res = await activityApi.list({
        page: apiActivitiesPage,
        per_page: 20,
        q: search.trim() || undefined,
        event_type: activityEventTypeFilter || undefined,
        entity_type: activityEntityTypeFilter || undefined,
        actor_role: activityActorRoleFilter || undefined,
        date_from: activityFromDate || undefined,
        date_to: activityToDate || undefined,
      });
      if (seq !== apiActivitiesSeqRef.current) return;
      setApiActivities(res.items);
      setApiActivitiesPagination(res.pagination);
    } catch (err) {
      if (seq !== apiActivitiesSeqRef.current) return;
      setApiActivities([]);
      setApiActivitiesError(formatAuthError(err, 'Unable to load activity logs from server.'));
    } finally {
      if (seq === apiActivitiesSeqRef.current) {
        setApiActivitiesLoading(false);
      }
    }
  }, [
    page,
    admin,
    apiActivitiesPage,
    search,
    activityEventTypeFilter,
    activityEntityTypeFilter,
    activityActorRoleFilter,
    activityFromDate,
    activityToDate,
  ]);

  useEffect(() => {
    setApiActivitiesPage(1);
  }, [search, activityEventTypeFilter, activityEntityTypeFilter, activityActorRoleFilter, activityFromDate, activityToDate]);

  useEffect(() => {
    if (page !== 'Activity Logs' || !admin) {
      apiActivitiesSeqRef.current += 1;
      return;
    }
    const delay = search.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void loadApiActivities();
    }, delay);
    return () => clearTimeout(timer);
  }, [page, admin, search, loadApiActivities]);

  async function openApiActivityDetail(logId: number, initialSummary?: ActivityLogDto | null) {
    const seq = ++apiActivityDetailSeqRef.current;
    setApiSelectedActivity(initialSummary ?? null);
    setApiActivityDetailError(null);
    setApiActivityDetailLoading(true);
    setModal('api_activity_details');
    try {
      const res = await activityApi.getById(logId);
      if (seq !== apiActivityDetailSeqRef.current) return;
      setApiSelectedActivity(res.activity);
    } catch (err) {
      if (seq !== apiActivityDetailSeqRef.current) return;
      setApiActivityDetailError(formatAuthError(err, 'Unable to load activity log details.'));
    } finally {
      if (seq === apiActivityDetailSeqRef.current) {
        setApiActivityDetailLoading(false);
      }
    }
  }

  const isAmbiguousMutationError = (err: unknown): boolean =>
    err instanceof TypeError || (err instanceof ApiError && err.status >= 500);

  const loadApiStaff = useCallback(async () => {
    if (page !== 'Team & Roles' || !admin) {
      apiStaffSeqRef.current += 1;
      return;
    }
    const seq = ++apiStaffSeqRef.current;
    setApiStaffLoading(true);
    setApiStaffError(null);
    try {
      const res = await staffApi.list();
      if (seq !== apiStaffSeqRef.current) return;
      setApiStaff(res.staff);
      setApiInvitations(res.invitations);
    } catch (err) {
      if (seq !== apiStaffSeqRef.current) return;
      setApiStaff([]);
      setApiInvitations([]);
      setApiStaffError(formatAuthError(err, 'Unable to load team members and invitations.'));
    } finally {
      if (seq === apiStaffSeqRef.current) {
        setApiStaffLoading(false);
      }
    }
  }, [page, admin]);

  useEffect(() => {
    if (page !== 'Team & Roles' || !admin) {
      apiStaffSeqRef.current += 1;
      return;
    }
    void loadApiStaff();
  }, [page, admin, loadApiStaff]);

  async function openApiStaffDetail(staffId: number, initialSummary?: StaffMemberDto | null) {
    const seq = ++apiStaffDetailSeqRef.current;
    setApiSelectedStaff(initialSummary ?? null);
    setApiStaffDetailError(null);
    setApiStaffDetailLoading(true);
    setModal('api_staff_details');
    try {
      const res = await staffApi.getById(staffId);
      if (seq !== apiStaffDetailSeqRef.current) return;
      setApiSelectedStaff(res.staff);
    } catch (err) {
      if (seq !== apiStaffDetailSeqRef.current) return;
      setApiStaffDetailError(formatAuthError(err, 'Unable to load team member details.'));
    } finally {
      if (seq === apiStaffDetailSeqRef.current) {
        setApiStaffDetailLoading(false);
      }
    }
  }

  function openInviteModal() {
    setEditingStaffIndex(null);
    setInviteFullName('');
    setInviteEmail('');
    setInviteRole('Billing Staff');
    setInviteError(null);
    setInviteAmbiguous(false);
    setModal('staff');
  }

  async function handleInviteSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (inviteSubmittingRef.current) return;
    const cleanName = inviteFullName.trim();
    const cleanEmail = inviteEmail.trim().toLowerCase();
    if (cleanName.length < 2 || cleanName.length > 120) {
      setInviteError('Full name must be between 2 and 120 characters.');
      setInviteAmbiguous(false);
      return;
    }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(cleanEmail)) {
      setInviteError('Enter a valid email address.');
      setInviteAmbiguous(false);
      return;
    }

    inviteSubmittingRef.current = true;
    setInviteSubmitting(true);
    setInviteError(null);
    setInviteAmbiguous(false);
    try {
      const res = await staffApi.createInvitation({
        name: cleanName,
        email: cleanEmail,
        role: inviteRole,
      });
      setModal(null);
      setInviteFullName('');
      setInviteEmail('');
      setInviteRole('Billing Staff');
      notify(`Invitation sent to ${res.invitation.invited_email}.`);
      await loadApiStaff();
    } catch (err) {
      if (isAmbiguousMutationError(err)) {
        setInviteAmbiguous(true);
        setInviteError(
          'Unable to confirm whether the invitation was sent due to a network or server error. Refresh the team list before retrying to avoid duplicate invitations.'
        );
      } else {
        setInviteAmbiguous(false);
        setInviteError(formatAuthError(err, 'Unable to send staff invitation.'));
      }
    } finally {
      inviteSubmittingRef.current = false;
      setInviteSubmitting(false);
    }
  }

  async function handleResendInvitation(inv: StaffInvitationDto) {
    if (resendInFlightRef.current !== null) return;
    resendInFlightRef.current = inv.id;
    setResendInFlightId(inv.id);
    setStaffActionError(null);
    try {
      const res = await staffApi.resendInvitation(inv.id);
      notify(`Invitation resent to ${res.invitation.invited_email}.`);
      await loadApiStaff();
    } catch (err) {
      if (isAmbiguousMutationError(err)) {
        setStaffActionError(
          'Unable to confirm whether the invitation resend completed. Refresh the team list before retrying.'
        );
      } else {
        setStaffActionError(formatAuthError(err, 'Unable to resend invitation.'));
      }
    } finally {
      resendInFlightRef.current = null;
      setResendInFlightId(null);
    }
  }

  async function handleConfirmRevokeInvitation() {
    if (!revokeConfirmTarget || revokeInFlightRef.current !== null) return;
    const target = revokeConfirmTarget;
    revokeInFlightRef.current = target.id;
    setRevokeInFlightId(target.id);
    setStaffActionError(null);
    try {
      await staffApi.revokeInvitation(target.id);
      setRevokeConfirmTarget(null);
      setModal(null);
      notify(`Cancelled invitation for ${target.invited_email}.`);
      await loadApiStaff();
    } catch (err) {
      if (isAmbiguousMutationError(err)) {
        setStaffActionError(
          'Unable to confirm whether the invitation was cancelled. Refresh the team list before retrying.'
        );
      } else {
        setStaffActionError(formatAuthError(err, 'Unable to cancel invitation.'));
      }
      setRevokeConfirmTarget(null);
      setModal(null);
    } finally {
      revokeInFlightRef.current = null;
      setRevokeInFlightId(null);
    }
  }

  async function handleConfirmStaffEdit() {
    if (!staffEditTarget || staffEditSubmittingRef.current) return;
    staffEditSubmittingRef.current = true;
    setStaffEditSubmitting(true);
    setStaffEditError(null);
    try {
      if (staffEditMode === 'role') {
        const res = await staffApi.updateRole(staffEditTarget.id, { role: staffEditNextRole });
        notify(`Updated role for ${res.staff.display_name} to ${res.staff.role}.`);
      } else {
        const res = await staffApi.updateStatus(staffEditTarget.id, { is_active: staffEditNextActive });
        notify(
          `${res.staff.is_active ? 'Activated' : 'Deactivated'} membership for ${res.staff.display_name}.`
        );
      }
      setModal(null);
      setStaffEditTarget(null);
      await loadApiStaff();
    } catch (err) {
      if (isAmbiguousMutationError(err)) {
        setStaffEditError(
          'Unable to confirm whether the update completed. Refresh the team list before retrying.'
        );
      } else {
        setStaffEditError(formatAuthError(err, 'Unable to update team member.'));
      }
    } finally {
      staffEditSubmittingRef.current = false;
      setStaffEditSubmitting(false);
    }
  }

  async function openApiInvoiceDetail(invoiceId: number, initialSummary?: UiInvoice | null, openReturnForm = false) {
    const seq = ++apiInvoiceDetailSeqRef.current;
    setApiSelectedInvoice(initialSummary ?? null);
    setApiInvoiceDetailError(null);
    setApiInvoiceDetailLoading(true);
    setApiInvoiceReturnsHistory([]);
    setApiReturnFormOpen(openReturnForm && admin);
    setApiReturnMode('full');
    setApiReturnQtyMap({});
    setApiReturnRestock(true);
    setApiReturnNotes('');
    setApiReturnError(null);
    setApiReturnAmbiguousFailure(false);
    setApiLastCreatedReturn(null);
    setApiDashboardError(null);
    setApiReportError(null);
    setApiExportError(null);
    setApiReportPage(1);
    setModal('api_invoice');
    try {
      const [invRes, retRes] = await Promise.all([
        invoicesApi.getById(invoiceId),
        returnsApi.listForInvoice(invoiceId),
      ]);
      if (seq !== apiInvoiceDetailSeqRef.current) return;
      const mappedInv = mapInvoiceDtoToUi(invRes.invoice);
      const mappedRets = retRes.returns.map(mapInvoiceReturnDtoToUi);
      setApiSelectedInvoice(mappedInv);
      setApiInvoiceReturnsHistory(mappedRets);
      const remaining = computeRemainingReturnQuantities(mappedInv, mappedRets);
      setApiReturnQtyMap(
        Object.fromEntries(mappedInv.items.map(item => [item.id, remaining[item.id] ?? 0]))
      );
    } catch (err) {
      if (seq !== apiInvoiceDetailSeqRef.current) return;
      setApiInvoiceDetailError(formatAuthError(err, 'Unable to load invoice details.'));
    } finally {
      if (seq === apiInvoiceDetailSeqRef.current) {
        setApiInvoiceDetailLoading(false);
      }
    }
  }

  const loadApiReturns = useCallback(async () => {
    if (page !== 'Returns' || !canBill) {
      apiReturnsSeqRef.current += 1;
      return;
    }
    const seq = ++apiReturnsSeqRef.current;
    setApiReturnsLoading(true);
    setApiReturnsError(null);
    try {
      const res = await returnsApi.list({
        page: apiReturnsPage,
        per_page: 20,
        q: search.trim() || undefined,
        return_type: returnTypeFilter || undefined,
        date_from: returnDateFromFilter || undefined,
        date_to: returnDateToFilter || undefined,
      });
      if (seq !== apiReturnsSeqRef.current) return;
      setApiReturns(res.items.map(mapInvoiceReturnDtoToUi));
      setApiReturnsPagination(res.pagination);
    } catch (err) {
      if (seq !== apiReturnsSeqRef.current) return;
      setApiReturns([]);
      setApiReturnsError(formatAuthError(err, 'Unable to load returns from server.'));
    } finally {
      if (seq === apiReturnsSeqRef.current) {
        setApiReturnsLoading(false);
      }
    }
  }, [page, canBill, apiReturnsPage, search, returnTypeFilter, returnDateFromFilter, returnDateToFilter]);

  useEffect(() => {
    setApiReturnsPage(1);
  }, [search, returnTypeFilter, returnDateFromFilter, returnDateToFilter]);

  useEffect(() => {
    if (page !== 'Returns' || !canBill) {
      apiReturnsSeqRef.current += 1;
      return;
    }
    const delay = search.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void loadApiReturns();
    }, delay);
    return () => clearTimeout(timer);
  }, [page, canBill, search, loadApiReturns]);

  async function openApiReturnDetails(ret: UiInvoiceReturn) {
    const seq = ++apiReturnDetailSeqRef.current;
    setApiSelectedReturn(ret);
    setApiReturnDetailInvoice(null);
    setApiReturnDetailError(null);
    setApiReturnDetailLoading(true);
    setModal('api_return_details');
    try {
      const [invRes, retRes] = await Promise.all([
        invoicesApi.getById(Number(ret.invoiceId)),
        returnsApi.listForInvoice(Number(ret.invoiceId)),
      ]);
      if (seq !== apiReturnDetailSeqRef.current) return;
      const mappedInv = mapInvoiceDtoToUi(invRes.invoice);
      const refreshedRet =
        retRes.returns.map(mapInvoiceReturnDtoToUi).find(r => r.id === ret.id) ?? ret;
      setApiSelectedReturn(refreshedRet);
      setApiReturnDetailInvoice(mappedInv);
    } catch (err) {
      if (seq !== apiReturnDetailSeqRef.current) return;
      setApiReturnDetailError(formatAuthError(err, 'Unable to load return details.'));
    } finally {
      if (seq === apiReturnDetailSeqRef.current) {
        setApiReturnDetailLoading(false);
      }
    }
  }

  async function submitApiReturn(e?: FormEvent) {
    if (e) e.preventDefault();
    if (!admin || !apiSelectedInvoice || apiReturnSubmittingRef.current) return;

    const remainingMap = computeRemainingReturnQuantities(apiSelectedInvoice, apiInvoiceReturnsHistory);
    const itemsToSubmit =
      apiReturnMode === 'full'
        ? apiSelectedInvoice.items.map(item => ({
            invoiceItemId: item.id,
            quantity: remainingMap[item.id] ?? 0,
            maxEligible: remainingMap[item.id] ?? 0,
          }))
        : apiSelectedInvoice.items
            .map(item => ({
              invoiceItemId: item.id,
              quantity: Number(apiReturnQtyMap[item.id] ?? 0),
              maxEligible: remainingMap[item.id] ?? 0,
            }))
            .filter(item => item.quantity > 0);

    const validation = buildCreateReturnRequest({
      mode: apiReturnMode,
      items: itemsToSubmit,
      restock: apiReturnRestock,
      notes: apiReturnNotes,
    });
    if ('error' in validation) {
      setApiReturnAmbiguousFailure(false);
      setApiReturnError(validation.error);
      return;
    }

    apiReturnSubmittingRef.current = true;
    setApiReturnSubmitting(true);
    setApiReturnError(null);
    setApiReturnAmbiguousFailure(false);

    try {
      const res = await returnsApi.createForInvoice(Number(apiSelectedInvoice.id), validation.payload);
      const createdRet = mapInvoiceReturnDtoToUi(res.return);
      const updatedInv = mapInvoiceDtoToUi(res.invoice);
      setApiSelectedInvoice(updatedInv);
      setApiLastCreatedReturn(createdRet);
      setApiReturnFormOpen(false);
      setApiReturnNotes('');

      const refreshedHistoryRes = await returnsApi.listForInvoice(Number(updatedInv.id)).catch(() => null);
      const refreshedHistory = refreshedHistoryRes
        ? refreshedHistoryRes.returns.map(mapInvoiceReturnDtoToUi)
        : [createdRet, ...apiInvoiceReturnsHistory];
      setApiInvoiceReturnsHistory(refreshedHistory);
      const nextRemaining = computeRemainingReturnQuantities(updatedInv, refreshedHistory);
      setApiReturnQtyMap(
        Object.fromEntries(updatedInv.items.map(item => [item.id, nextRemaining[item.id] ?? 0]))
      );

      await Promise.all([
        loadApiReturns(),
        loadApiInvoices(),
        apiReturnRestock ? loadApiInventory() : Promise.resolve(),
        updatedInv.customerId ? loadApiCustomers() : Promise.resolve(),
      ]);
      notify(`Return processed. Refund: ${money(Number(createdRet.refundAmount))}.`);
    } catch (err) {
      if (err instanceof ApiError) {
        setApiReturnAmbiguousFailure(false);
        setApiReturnError(formatAuthError(err, 'Unable to process return.'));
      } else {
        setApiReturnAmbiguousFailure(true);
        setApiReturnError(
          'Connection issue while processing return. Please check Returns or Invoice History before retrying so a duplicate return is not submitted.'
        );
      }
    } finally {
      apiReturnSubmittingRef.current = false;
      setApiReturnSubmitting(false);
    }
  }

  const loadAdjustSearchResults = useCallback(async (queryText: string) => {
    if (!admin) return;
    const seq = ++adjustSearchSeqRef.current;
    setAdjustSearchLoading(true);
    setAdjustSearchError(null);
    try {
      const res = await inventoryApi.list({
        page: 1,
        per_page: 20,
        q: queryText.trim() || undefined,
      });
      if (seq !== adjustSearchSeqRef.current) return;
      const items = res.items.map(mapInventoryItemDtoToUi);
      setAdjustSearchResults(items);
      if (queryText.trim()) {
        setFound(prev => (prev && items.some(item => item.id === prev.id) ? prev : items[0] || null));
      } else {
        setFound(prev => prev || items[0] || null);
      }
    } catch (err) {
      if (seq !== adjustSearchSeqRef.current) return;
      setAdjustSearchResults([]);
      setAdjustSearchError(formatAuthError(err, 'Unable to search inventory parts.'));
    } finally {
      if (seq === adjustSearchSeqRef.current) {
        setAdjustSearchLoading(false);
      }
    }
  }, [admin]);

  useEffect(() => {
    if (modal !== 'adjust') {
      adjustSearchSeqRef.current += 1;
      setAdjustSearch('');
      setAdjustSearchError(null);
      setAdjustSearchLoading(false);
      return;
    }
    const delay = adjustSearch.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void loadAdjustSearchResults(adjustSearch);
    }, delay);
    return () => clearTimeout(timer);
  }, [modal, adjustSearch, loadAdjustSearchResults]);

  const loadApiPurchases = useCallback(async () => {
    if (page !== 'Purchases' || !admin) return;
    setApiPurchasesLoading(true);
    setApiPurchasesError(null);
    try {
      const res = await purchasesApi.list({
        page: apiPurchasesPage,
        per_page: 20,
        supplier_id: purchaseSupplierFilter ? Number(purchaseSupplierFilter) : undefined,
        date_from: purchaseDateFilter || undefined,
        date_to: purchaseDateFilter || undefined,
        q: search.trim() || undefined,
      });
      setApiPurchases(res.items.map(mapPurchaseDtoToUi));
      setApiPurchasesPagination(res.pagination);
    } catch (err) {
      setApiPurchases([]);
      setApiPurchasesError(formatAuthError(err, 'Unable to load purchases from server.'));
    } finally {
      setApiPurchasesLoading(false);
    }
  }, [page, admin, apiPurchasesPage, purchaseSupplierFilter, purchaseDateFilter, search]);

  useEffect(() => {
    setApiPurchasesPage(1);
  }, [purchaseSupplierFilter, purchaseDateFilter, search]);

  useEffect(() => {
    void loadApiPurchases();
  }, [loadApiPurchases]);

  const searchPurchaseFilterSuppliers = useCallback(async (queryText: string, targetPage = 1, append = false) => {
    if (page !== 'Purchases' || !admin) return;
    const seq = ++purchaseFilterSupplierSeqRef.current;
    setPurchaseFilterSupplierLoading(true);
    setPurchaseFilterSupplierError(null);
    try {
      const res = await suppliersApi.list({
        page: targetPage,
        per_page: 20,
        q: queryText.trim() || undefined,
      });
      if (seq !== purchaseFilterSupplierSeqRef.current) return;
      const mapped = res.items.map(mapContactDtoToUi);
      setPurchaseFilterSuppliers(prev => (append ? mergeUniqueById(prev, mapped) : mapped));
      setPurchaseFilterSupplierPagination(res.pagination);
    } catch (err) {
      if (seq !== purchaseFilterSupplierSeqRef.current) return;
      if (!append) setPurchaseFilterSuppliers([]);
      setPurchaseFilterSupplierError(formatAuthError(err, 'Unable to load suppliers for filter.'));
    } finally {
      if (seq === purchaseFilterSupplierSeqRef.current) {
        setPurchaseFilterSupplierLoading(false);
      }
    }
  }, [page, admin]);

  useEffect(() => {
    if (page !== 'Purchases' || !admin) {
      purchaseFilterSupplierSeqRef.current += 1;
      return;
    }
    const delay = purchaseFilterSupplierQuery.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void searchPurchaseFilterSuppliers(purchaseFilterSupplierQuery, 1, false);
    }, delay);
    return () => clearTimeout(timer);
  }, [page, admin, purchaseFilterSupplierQuery, searchPurchaseFilterSuppliers]);

  const loadPosProducts = useCallback(
    async (queryText: string, targetPage: number, catFilter: string, stkFilter: string) => {
      if (page !== 'Billing / POS' || !canBill) return;
      const seq = ++posProductSeqRef.current;
      setPosProductsLoading(true);
      setPosProductsError(null);
      try {
        const res = await productsApi.list({
          page: targetPage,
          per_page: 12,
          q: queryText.trim() || undefined,
          category: catFilter !== 'All categories' ? catFilter : undefined,
          stock_status: mapStockFilterToApi(stkFilter) || undefined,
        });
        if (seq !== posProductSeqRef.current) return;
        setPosProducts(res.items.map(mapProductDtoToUi));
        setPosProductsPagination(res.pagination);
      } catch (err) {
        if (seq !== posProductSeqRef.current) return;
        setPosProducts([]);
        setPosProductsError(formatAuthError(err, 'Unable to load POS catalogue from server.'));
      } finally {
        if (seq === posProductSeqRef.current) {
          setPosProductsLoading(false);
        }
      }
    },
    [page, canBill]
  );

  useEffect(() => {
    setPosProductsPage(1);
  }, [search, category, stockFilter]);

  useEffect(() => {
    if (page !== 'Billing / POS' || !canBill) {
      posProductSeqRef.current += 1;
      return;
    }
    const delay = search.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void loadPosProducts(search, posProductsPage, category, stockFilter);
    }, delay);
    return () => clearTimeout(timer);
  }, [page, canBill, search, posProductsPage, category, stockFilter, loadPosProducts]);

  const searchPosCustomers = useCallback(
    async (queryText: string, targetPage = 1, append = false) => {
      if (page !== 'Billing / POS' || !canBill || posCustomerMode !== 'registered') return;
      const seq = ++posCustomerSeqRef.current;
      setPosCustomersLoading(true);
      setPosCustomersError(null);
      try {
        const res = await customersApi.list({
          page: targetPage,
          per_page: 20,
          q: queryText.trim() || undefined,
        });
        if (seq !== posCustomerSeqRef.current) return;
        const mapped = res.items.map(mapContactDtoToUi);
        setPosCustomers(prev => (append ? mergeUniqueById(prev, mapped) : mapped));
        setPosCustomersPagination(res.pagination);
      } catch (err) {
        if (seq !== posCustomerSeqRef.current) return;
        if (!append) setPosCustomers([]);
        setPosCustomersError(formatAuthError(err, 'Unable to search registered customers.'));
      } finally {
        if (seq === posCustomerSeqRef.current) {
          setPosCustomersLoading(false);
        }
      }
    },
    [page, canBill, posCustomerMode]
  );

  useEffect(() => {
    if (page !== 'Billing / POS' || !canBill || posCustomerMode !== 'registered') {
      posCustomerSeqRef.current += 1;
      return;
    }
    const delay = posCustomerQuery.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void searchPosCustomers(posCustomerQuery, 1, false);
    }, delay);
    return () => clearTimeout(timer);
  }, [page, canBill, posCustomerMode, posCustomerQuery, searchPosCustomers]);

  const searchPurchaseSuppliers = useCallback(async (queryText: string, targetPage = 1, append = false) => {
    if (!admin) return;
    const seq = ++purchaseSupplierSeqRef.current;
    setPurchaseSupplierSearchLoading(true);
    setPurchaseSupplierSearchError(null);
    try {
      const res = await suppliersApi.list({
        page: targetPage,
        per_page: 20,
        q: queryText.trim() || undefined,
      });
      if (seq !== purchaseSupplierSeqRef.current) return;
      const mapped = res.items.map(mapContactDtoToUi);
      setPurchaseFormSuppliers(prev => (append ? mergeUniqueById(prev, mapped) : mapped));
      setPurchaseSupplierPagination(res.pagination);
      if (!append) {
        setPurchaseFormSupplierId(prevId => {
          if (prevId && mapped.some(s => s.id === prevId)) {
            const match = mapped.find(s => s.id === prevId) || null;
            if (match) setPurchaseSelectedSupplierCache(match);
            return prevId;
          }
          if (!prevId && mapped[0]) {
            setPurchaseSelectedSupplierCache(mapped[0]);
            return mapped[0].id;
          }
          return prevId;
        });
      }
    } catch (err) {
      if (seq !== purchaseSupplierSeqRef.current) return;
      if (!append) setPurchaseFormSuppliers([]);
      setPurchaseSupplierSearchError(formatAuthError(err, 'Unable to search suppliers.'));
    } finally {
      if (seq === purchaseSupplierSeqRef.current) {
        setPurchaseSupplierSearchLoading(false);
      }
    }
  }, [admin]);

  const searchPurchaseProducts = useCallback(async (queryText: string, targetPage = 1, append = false) => {
    if (!admin) return;
    const seq = ++purchaseProductSeqRef.current;
    setPurchaseProductSearchLoading(true);
    setPurchaseProductSearchError(null);
    try {
      const res = await productsApi.list({
        page: targetPage,
        per_page: 20,
        q: queryText.trim() || undefined,
      });
      if (seq !== purchaseProductSeqRef.current) return;
      const mapped = res.items.map(mapProductDtoToUi);
      setPurchaseFormProducts(prev => (append ? mergeUniqueById(prev, mapped) : mapped));
      setPurchaseProductPagination(res.pagination);
      setPurchaseSelectedProductsMap(prevMap => {
        const nextMap = { ...prevMap };
        for (const p of mapped) {
          if (nextMap[p.id]) nextMap[p.id] = p;
        }
        return nextMap;
      });
      if (!append && mapped[0]) {
        setPurchaseFormLines(prevLines => {
          if (prevLines.length === 1 && !prevLines[0].productId) {
            setPurchaseSelectedProductsMap(prevMap => ({ ...prevMap, [mapped[0].id]: mapped[0] }));
            return [{ productId: mapped[0].id, quantity: prevLines[0].quantity }];
          }
          return prevLines;
        });
      }
    } catch (err) {
      if (seq !== purchaseProductSeqRef.current) return;
      if (!append) setPurchaseFormProducts([]);
      setPurchaseProductSearchError(formatAuthError(err, 'Unable to search spare parts.'));
    } finally {
      if (seq === purchaseProductSeqRef.current) {
        setPurchaseProductSearchLoading(false);
      }
    }
  }, [admin]);

  useEffect(() => {
    if (modal !== 'purchase') {
      purchaseSupplierSeqRef.current += 1;
      purchaseProductSeqRef.current += 1;
      setPurchaseSupplierQuery('');
      setPurchaseProductQuery('');
      setPurchaseSupplierSearchError(null);
      setPurchaseProductSearchError(null);
      return;
    }
    const delay = purchaseSupplierQuery.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void searchPurchaseSuppliers(purchaseSupplierQuery, 1, false);
    }, delay);
    return () => clearTimeout(timer);
  }, [modal, purchaseSupplierQuery, searchPurchaseSuppliers]);

  useEffect(() => {
    if (modal !== 'purchase') return;
    const delay = purchaseProductQuery.trim() ? 200 : 0;
    const timer = setTimeout(() => {
      void searchPurchaseProducts(purchaseProductQuery, 1, false);
    }, delay);
    return () => clearTimeout(timer);
  }, [modal, purchaseProductQuery, searchPurchaseProducts]);

  async function openPurchaseModal() {
    if (!admin) return;
    purchaseSubmittingRef.current = false;
    setPurchaseFormError(null);
    setPurchaseSupplierQuery('');
    setPurchaseProductQuery('');
    setPurchaseSupplierSearchError(null);
    setPurchaseProductSearchError(null);
    setPurchaseSelectedSupplierCache(null);
    setPurchaseSelectedProductsMap({});
    setPurchaseFormSupplierId('');
    setPurchaseFormLines([{ productId: '', quantity: 1 }]);
    setModal('purchase');
  }

  async function openPurchaseDetails(p: UiPurchase) {
    setSelectedApiPurchase(p);
    setPurchaseDetailError(null);
    setPurchaseDetailLoading(true);
    setModal('purchase_details');
    try {
      const res = await purchasesApi.getById(Number(p.id));
      setSelectedApiPurchase(mapPurchaseDtoToUi(res.purchase));
    } catch (err) {
      setPurchaseDetailError(formatAuthError(err, 'Unable to load full purchase details.'));
    } finally {
      setPurchaseDetailLoading(false);
    }
  }

  async function createApiPurchase(e: FormEvent) {
    e.preventDefault();
    if (purchaseSubmittingRef.current || !admin) return;
    const validation = buildCreatePurchaseRequest({
      supplierId: purchaseFormSupplierId,
      lines: purchaseFormLines,
    });
    if ('error' in validation) {
      setPurchaseFormError(validation.error);
      return;
    }

    purchaseSubmittingRef.current = true;
    setPurchaseFormSubmitting(true);
    setPurchaseFormError(null);
    try {
      const res = await purchasesApi.create(validation.payload);
      const created = mapPurchaseDtoToUi(res.purchase);
      setModal(null);
      await Promise.all([
        loadApiPurchases(),
        loadApiInventory(),
        loadApiSuppliers(),
        loadApiMovements(),
        searchPurchaseFilterSuppliers(purchaseFilterSupplierQuery, 1, false),
      ]);
      notify(`Purchase ${created.purchaseNumber} recorded (${created.totalUnits} units).`);
    } catch (err) {
      setPurchaseFormError(formatAuthError(err, 'Unable to record purchase.'));
    } finally {
      purchaseSubmittingRef.current = false;
      setPurchaseFormSubmitting(false);
    }
  }

  useEffect(() => {
    if (role === 'Billing Staff' && page === 'Dashboard') {
      setPage('Billing / POS');
    }
    if (role === 'Viewer' && (page === 'Billing / POS' || page === 'Barcode Stock Manager' || page === 'Purchases')) {
      setPage('Dashboard');
    }
  }, [role, page]);

  function navigate(name: string) {
    setPage(name);
  }

  function addToCart(p: Product) {
    if (!p.active) {
      notify('Inactive product cannot be added to cart.');
      return;
    }
    const current = cart.find(i => i.product.id === p.id)?.qty || 0;
    if (current >= p.stock) {
      notify(p.stock ? `Maximum available stock reached (${p.stock} units).` : 'This product is out of stock.');
      return;
    }
    setCart(c =>
      c.some(i => i.product.id === p.id)
        ? c.map(i => (i.product.id === p.id ? { ...i, qty: i.qty + 1 } : i))
        : [...c, { product: p, qty: 1 }]
    );
    notify(`Added "${p.name}" to invoice`);
  }

  async function handleScan(code = scan) {
    const trimmed = code.trim();
    if (!trimmed) return;
    if (lookupInFlightRef.current === trimmed) return;
    lookupInFlightRef.current = trimmed;
    setScan('');

    try {
      const res = await productsApi.lookupByCode(trimmed);
      const p = mapProductDtoToUi(res.product);
      setUnknown(false);
      setAdjustError(null);
      setFound(p);
      if (page === 'Billing / POS') {
        addToCart(p);
      } else {
        notify(`Found: ${p.name} (${p.stock} in stock)`);
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        setUnknown(true);
        setFound(null);
        setProductFormError(null);
        setDraft({ ...blankProduct, barcode: trimmed, sku: `AP-${trimmed.slice(-6)}` });
        notify('Barcode not recognized. You can register it as a new product.');
      } else {
        notify(formatAuthError(err, 'Product lookup failed.'));
      }
    } finally {
      lookupInFlightRef.current = null;
      scanRef.current?.focus();
    }
  }

  async function saveProduct(e: FormEvent) {
    e.preventDefault();
    if (productSubmitting) return;
    if (!admin) {
      setProductFormError('Admin permission required to modify products.');
      return;
    }
    if (!draft.name.trim() || !draft.sku.trim() || !draft.barcode.trim()) {
      setProductFormError('Product name, SKU, and barcode are required.');
      return;
    }

    setProductFormError(null);
    setProductSubmitting(true);
    try {
      const res = draft.id
        ? await productsApi.update(Number(draft.id), mapUiDraftToUpdateProduct(draft))
        : await productsApi.create(mapUiDraftToCreateProduct(draft));
      const saved = mapProductDtoToUi(res.product);
      setModal(null);
      setFound(saved);
      setUnknown(false);
      await loadApiProducts();
      void loadCatalogueOptions();
      notify(`Saved "${saved.name}" successfully.`);
    } catch (err) {
      setProductFormError(formatAuthError(err, 'Unable to save product.'));
    } finally {
      setProductSubmitting(false);
    }
  }

  async function deactivateApiProduct(productId: number) {
    if (productSubmitting || !admin) return;
    setProductFormError(null);
    setProductSubmitting(true);
    try {
      await productsApi.deactivate(productId);
      setModal(null);
      await loadApiProducts();
      void loadCatalogueOptions();
      notify('Product deactivated.');
    } catch (err) {
      setProductFormError(formatAuthError(err, 'Unable to deactivate product.'));
    } finally {
      setProductSubmitting(false);
    }
  }

  async function saveContact(e: FormEvent) {
    e.preventDefault();
    if (contactSubmitting) return;
    const isSupplierPage = page === 'Suppliers';
    if (isSupplierPage && !admin) {
      setContactFormError('Admin permission required to manage suppliers.');
      return;
    }
    if (!isSupplierPage && !admin && !canBill) {
      setContactFormError('Permission required to manage customers.');
      return;
    }
    const validationErr = validateContactForm(contact);
    if (validationErr) {
      setContactFormError(validationErr);
      return;
    }

    setContactFormError(null);
    setContactSubmitting(true);
    try {
      if (isSupplierPage) {
        const res = contact.id
          ? await suppliersApi.update(Number(contact.id), mapUiContactToUpdateRequest(contact))
          : await suppliersApi.create(mapUiContactToCreateRequest(contact));
        setModal(null);
        setContact(mapContactDtoToUi(res.supplier));
        await loadApiSuppliers();
        notify(`Saved supplier "${res.supplier.name}".`);
      } else {
        const res = contact.id
          ? await customersApi.update(Number(contact.id), mapUiContactToUpdateRequest(contact))
          : await customersApi.create(mapUiContactToCreateRequest(contact));
        setModal(null);
        setContact(mapContactDtoToUi(res.customer));
        await loadApiCustomers();
        notify(`Saved customer "${res.customer.name}".`);
      }
    } catch (err) {
      setContactFormError(formatAuthError(err, 'Unable to save contact.'));
    } finally {
      setContactSubmitting(false);
    }
  }

  async function deactivateApiContact(contactId: number) {
    if (contactSubmitting || !admin) return;
    const isSupplierPage = page === 'Suppliers';
    setContactFormError(null);
    setContactSubmitting(true);
    try {
      if (isSupplierPage) {
        await suppliersApi.deactivate(contactId);
        setModal(null);
        await loadApiSuppliers();
        notify('Supplier deactivated.');
      } else {
        await customersApi.deactivate(contactId);
        setModal(null);
        await loadApiCustomers();
        notify('Customer deactivated.');
      }
    } catch (err) {
      setContactFormError(formatAuthError(err, 'Unable to deactivate contact.'));
    } finally {
      setContactSubmitting(false);
    }
  }

  async function adjustStock(amount: number, reason: string) {
    if (adjustSubmittingRef.current) return;
    if (!admin) {
      const msg = 'Admin permission required to adjust stock.';
      setAdjustError(msg);
      notify(msg);
      return;
    }
    if (!found) {
      const msg = 'Please select a spare part first.';
      setAdjustError(msg);
      notify(msg);
      return;
    }
    const validation = validateStockAdjustmentInput({
      productId: Number(found.id),
      quantity: amount,
      reason,
    });
    if ('error' in validation) {
      setAdjustError(validation.error);
      notify(validation.error);
      return;
    }

    adjustSubmittingRef.current = true;
    setAdjustSubmitting(true);
    setAdjustError(null);
    try {
      const res = await inventoryApi.createAdjustment(validation.payload);
      const updated = mapInventoryItemDtoToUi(res.product);
      setFound(updated);
      setQty(1);
      setModal(null);
      await Promise.all([loadApiInventory(), loadApiMovements()]);
      notify(`Updated stock for ${updated.name}: now ${updated.stock} units.`);
    } catch (err) {
      const msg = formatAuthError(err, 'Stock adjustment failed.');
      setAdjustError(msg);
      notify(msg);
    } finally {
      adjustSubmittingRef.current = false;
      setAdjustSubmitting(false);
    }
  }

  const loadPosCustomerOpenInvoices = useCallback(async (customerId: number) => {
    if (!Number.isInteger(customerId) || customerId < 1 || !canBill) {
      setPosOpenCustomerInvoices([]);
      setPosOpenInvoicesError(null);
      setPosOpenInvoicesLoading(false);
      return;
    }
    const seq = ++posOpenInvoicesSeqRef.current;
    setPosOpenInvoicesLoading(true);
    setPosOpenInvoicesError(null);
    try {
      const firstPage = await invoicesApi.list({ customer_id: customerId, page: 1, per_page: 100 });
      if (seq !== posOpenInvoicesSeqRef.current) return;
      const allDtos = [...firstPage.items];
      const maxPages = Math.min(firstPage.pagination.pages || 1, 10);
      for (let p = 2; p <= maxPages; p += 1) {
        const next = await invoicesApi.list({ customer_id: customerId, page: p, per_page: 100 });
        if (seq !== posOpenInvoicesSeqRef.current) return;
        allDtos.push(...next.items);
      }
      const collectible = allDtos
        .map(mapInvoiceDtoToUi)
        .filter(inv => inv.returnStatus !== 'full' && (parseMoneyToPaise(inv.balanceDue) ?? 0) > 0)
        .sort((a, b) => {
          const aMs = a.issuedAt ? Date.parse(a.issuedAt) : Number.NaN;
          const bMs = b.issuedAt ? Date.parse(b.issuedAt) : Number.NaN;
          if (Number.isFinite(aMs) && Number.isFinite(bMs) && aMs !== bMs) {
            return aMs - bMs;
          }
          return (Number(a.id) || 0) - (Number(b.id) || 0);
        });
      setPosOpenCustomerInvoices(collectible);
      const pendingForCustomer =
        authUser?.id && authShop?.id
          ? posPendingCombinedAttemptsRef.current[
              getPaymentAttemptScopeKey(authUser.id, authShop.id, String(customerId))
            ]
          : undefined;
      if (collectible.length > 0 && !pendingForCustomer) {
        setPosCombinedEnabled(true);
        setPosCombinedAutoMode(true);
      }
    } catch (err) {
      if (seq !== posOpenInvoicesSeqRef.current) return;
      setPosOpenCustomerInvoices([]);
      setPosOpenInvoicesError(formatAuthError(err, 'Unable to load customer open invoices.'));
    } finally {
      if (seq === posOpenInvoicesSeqRef.current) {
        setPosOpenInvoicesLoading(false);
      }
    }
  }, [canBill, authUser?.id, authShop?.id]);

  useEffect(() => {
    // Synchronously reset combined POS state and cancel any in-flight Customer A invoice request.
    posOpenInvoicesSeqRef.current += 1;
    setPosOpenCustomerInvoices([]);
    setPosOpenInvoicesError(null);
    setPosOpenInvoicesLoading(false);
    setPosCombinedEnabled(false);
    setPosCombinedAutoMode(true);
    setPosOldAllocations({});
    setPosNewInvoiceAllocInput('');
    setPosCombinedReconcileNotice(null);
    setPosCheckoutError(null);
    setPosAmbiguousFailure(false);

    if (posCustomerMode !== 'registered' || !posSelectedCustomerId.trim()) {
      return;
    }
    const cid = Number(posSelectedCustomerId);
    if (Number.isInteger(cid) && cid > 0) {
      void loadPosCustomerOpenInvoices(cid);
    }
    if (authUser?.id && authShop?.id) {
      const scopeKey = getPaymentAttemptScopeKey(authUser.id, authShop.id, posSelectedCustomerId);
      const pending = posPendingCombinedAttemptsRef.current[scopeKey];
      if (pending) {
        setPosCombinedEnabled(true);
        setPosCombinedAutoMode(false);
        setMethod(pending.payload.payment_method);
        setPayment(String(pending.payload.total_tendered));
        setDiscount(pending.payload.discount_percent ?? 0);
        const oldMap: Record<string, string> = {};
        for (const a of pending.payload.old_invoice_allocations) {
          oldMap[String(a.invoice_id)] = String(a.allocated_amount);
        }
        setPosOldAllocations(oldMap);
        setPosNewInvoiceAllocInput(String(pending.payload.new_invoice_allocated_amount));
      }
    }
  }, [
    posCustomerMode,
    posSelectedCustomerId,
    authUser?.id,
    authShop?.id,
    loadPosCustomerOpenInvoices,
  ]);

  useEffect(() => {
    if (
      posCustomerMode !== 'registered' ||
      !posCombinedEnabled ||
      method === 'Credit'
    ) {
      return;
    }
    const hasPending =
      Boolean(authUser?.id && authShop?.id && posSelectedCustomerId.trim()) &&
      Boolean(
        posPendingCombinedAttemptsRef.current[
          getPaymentAttemptScopeKey(authUser!.id, authShop!.id, posSelectedCustomerId)
        ]
      );
    const t = computeCombinedInvoiceTotalsPaise(
      cart.map(i => ({ unitPrice: i.product.price, quantity: i.qty })),
      discount
    );
    const newTotalPaise = 'error' in t ? 0 : t.totalPaise;
    const next = computeNextPosCombinedState({
      nextPayment: payment,
      currentAutoMode: posCombinedAutoMode,
      currentOldAllocations: posOldAllocations,
      currentNewInvoiceAllocInput: posNewInvoiceAllocInput,
      openInvoices: posOpenCustomerInvoices,
      newInvoiceTotalPaise: newTotalPaise,
      hasPendingAttempt: hasPending,
    });
    if (hasPending) return;
    if (!next.autoMode) return;
    setPosCombinedAutoMode(next.autoMode);
    setPosOldAllocations(next.oldAllocations);
    setPosNewInvoiceAllocInput(next.newInvoiceAllocInput);
  }, [
    posCustomerMode,
    posCombinedEnabled,
    posCombinedAutoMode,
    method,
    payment,
    cart,
    discount,
    posOpenCustomerInvoices,
    authUser?.id,
    authShop?.id,
    posSelectedCustomerId,
  ]);

  function clearPosCombinedPendingAttempt(customerId: string) {
    if (!authUser?.id || !authShop?.id) return;
    const scopeKey = getPaymentAttemptScopeKey(authUser.id, authShop.id, customerId);
    removeScopedCombinedCheckoutAttempt(authUser.id, authShop.id, customerId);
    setPosPendingCombinedAttempts(prev => {
      if (!(scopeKey in prev)) return prev;
      const next = { ...prev };
      delete next[scopeKey];
      return next;
    });
  }

  async function reconcilePosCombinedAttempt(attempt: StoredCombinedCheckoutAttempt) {
    setPosCombinedReconciling(true);
    setPosCombinedReconcileNotice(null);
    try {
      const cid = Number(attempt.customerId);
      const [payRes, invRes] = await Promise.all([
        customerPaymentsApi.list(cid, { page: 1, per_page: 10 }),
        invoicesApi.list({ customer_id: cid, page: 1, per_page: 20 }),
      ]);
      const payments = payRes.items.map(mapCustomerPaymentDtoToUi);
      const invoices = invRes.items.map(mapInvoiceDtoToUi);
      const rec = await reconcileCombinedCheckoutAttempt(attempt, payments, invoices);

      if (rec.status === 'matched' && rec.matchedInvoice && rec.matchedPayment) {
        clearPosCombinedPendingAttempt(attempt.customerId);
        setPosCheckoutError(null);
        setPosAmbiguousFailure(false);
        setCart([]);
        setDiscount(0);
        setPayment('');
        setPosOldAllocations({});
        setPosNewInvoiceAllocInput('');
        setPosCombinedEnabled(false);
        setPosCombinedAutoMode(true);
        try {
          const custRes = await customersApi.getById(cid);
          const refreshedCust = mapContactDtoToUi(custRes.customer);
          setPosSelectedCustomerCache(refreshedCust);
          setApiCustomers(prev => prev.map(c => (c.id === refreshedCust.id ? refreshedCust : c)));
          setLastCombinedCheckoutResult({
            invoice: rec.matchedInvoice,
            payment: rec.matchedPayment,
            customerBalance: String(refreshedCust.balance.toFixed(2)),
            updatedInvoices: [],
          });
        } catch {
          setLastCombinedCheckoutResult({
            invoice: rec.matchedInvoice,
            payment: rec.matchedPayment,
            customerBalance: String(posSelectedCustomerCache?.balance ?? '0.00'),
            updatedInvoices: [],
          });
        }
        void loadPosProducts(search, posProductsPage, category, stockFilter);
        void loadPosCustomerOpenInvoices(cid);
        notify(`Recovered combined checkout ${rec.matchedInvoice.invoiceNumber}!`);
      } else if (rec.status === 'integrity_error') {
        setPosCombinedReconcileNotice(rec.reason || 'Combined checkout reconciliation integrity error.');
      } else {
        setPosCombinedReconcileNotice(
          `No matching checkout (${attempt.expectedInvoiceNumber} / ${attempt.expectedPaymentNumber}) found yet. Because server visibility may be delayed or uncertain, modified attempts remain blocked and the original idempotency key is preserved.`
        );
      }
      void loadPosCustomerOpenInvoices(cid);
    } catch (err) {
      setPosCombinedReconcileNotice(
        formatAuthError(err, 'Unable to verify server history for pending combined checkout.')
      );
    } finally {
      setPosCombinedReconciling(false);
    }
  }

  async function executeCombinedCheckoutAttempt(attemptToSend: StoredCombinedCheckoutAttempt) {
    if (invoiceSubmittingRef.current || !canBill) return;
    const cidStr = attemptToSend.customerId;
    const scopeKey = getPaymentAttemptScopeKey(
      attemptToSend.userId,
      attemptToSend.shopId,
      cidStr
    );

    // Always persist before sending POST so reload mid-flight preserves the attempt.
    const saved = saveScopedCombinedCheckoutAttempt(attemptToSend);
    if (!saved.ok) {
      setPosCombinedStorageError(saved.error);
      setPosCheckoutError(saved.error);
      return;
    }
    setPosCombinedStorageError(null);
    setPosPendingCombinedAttempts(prev => ({ ...prev, [scopeKey]: attemptToSend }));

    invoiceSubmittingRef.current = true;
    setInvoiceSubmitting(true);
    setPosCheckoutError(null);
    setPosAmbiguousFailure(false);
    setPosCombinedReconcileNotice(null);

    try {
      const res = await invoicesApi.combinedCheckout(
        attemptToSend.payload,
        attemptToSend.idempotencyKey
      );
      clearPosCombinedPendingAttempt(cidStr);
      const mapped = mapCombinedCheckoutResponseToUi(res);
      setLastCombinedCheckoutResult(mapped);
      setCart([]);
      setDiscount(0);
      setPayment('');
      setMethod('Cash');
      setPosOldAllocations({});
      setPosNewInvoiceAllocInput('');
      setPosCombinedEnabled(false);
      setPosCombinedAutoMode(true);
      const newBalNum = Number(mapped.customerBalance) || 0;
      setPosSelectedCustomerCache(prev => (prev && prev.id === cidStr ? { ...prev, balance: newBalNum } : prev));
      setApiCustomers(prev => prev.map(c => (c.id === cidStr ? { ...c, balance: newBalNum } : c)));
      void loadPosProducts(search, posProductsPage, category, stockFilter);
      void loadPosCustomerOpenInvoices(Number(cidStr));
      notify(`Combined checkout ${mapped.invoice.invoiceNumber} completed!`);
    } catch (err) {
      const classified = classifyPaymentSubmitError(err);
      if (classified.disposition === 'reconcile_409') {
        setPosAmbiguousFailure(true);
        setPosCheckoutError(classified.message);
        await reconcilePosCombinedAttempt(attemptToSend);
      } else if (
        classified.disposition === 'definite_stale_400' ||
        classified.disposition === 'definite_rejection'
      ) {
        clearPosCombinedPendingAttempt(cidStr);
        setPosAmbiguousFailure(false);
        setPosCheckoutError(classified.message);
        if (classified.disposition === 'definite_stale_400') {
          void loadPosCustomerOpenInvoices(Number(cidStr));
        }
      } else {
        const persisted = saveScopedCombinedCheckoutAttempt(attemptToSend);
        if (!persisted.ok) {
          setPosCombinedStorageError(persisted.error);
        }
        setPosPendingCombinedAttempts(prev => ({ ...prev, [scopeKey]: attemptToSend }));
        setPosAmbiguousFailure(true);
        setPosCheckoutError(classified.message);
      }
    } finally {
      invoiceSubmittingRef.current = false;
      setInvoiceSubmitting(false);
    }
  }

  async function completeInvoice() {
    if (invoiceSubmittingRef.current || !canBill) return;
    if (posCustomerMode === 'registered' && !posSelectedCustomerId.trim()) {
      setPosCheckoutError('Please select a registered customer or switch to Walk-in Customer.');
      return;
    }

    const cidTrimmed = posSelectedCustomerId.trim();
    const standardGuard = canStartStandardOrCreditCheckout(posPendingCombinedAttempts, {
      customerMode: posCustomerMode,
      userId: authUser?.id,
      shopId: authShop?.id,
      customerId: cidTrimmed,
    });

    // Prevent Credit or standard POST /api/invoices bypass when an unresolved combined attempt exists.
    if (!standardGuard.allowed && (!posCombinedEnabled || method === 'Credit')) {
      setPosAmbiguousFailure(true);
      setPosCheckoutError(standardGuard.reason);
      return;
    }

    if (!cart.length && !standardGuard.pendingAttempt) return;

    if (posCustomerMode === 'registered' && posCombinedEnabled && method !== 'Credit') {
      if (!authUser?.id || !authShop?.id) {
        setPosCheckoutError('Authenticated user and shop context are required for combined checkout.');
        return;
      }
      const scopeKey = getPaymentAttemptScopeKey(authUser.id, authShop.id, cidTrimmed);
      const pendingAttempt = posPendingCombinedAttempts[scopeKey] ?? null;

      if (pendingAttempt && !cart.length) {
        // Post-reload exact retry does not depend on cart being populated.
        await executeCombinedCheckoutAttempt(pendingAttempt);
        return;
      }

      const totalsPaise = computeCombinedInvoiceTotalsPaise(
        cart.map(i => ({ unitPrice: i.product.price, quantity: i.qty })),
        discount
      );
      if ('error' in totalsPaise) {
        setPosCheckoutError(totalsPaise.error);
        return;
      }

      const oldAllocEntries = posOpenCustomerInvoices
        .filter(inv => {
          const raw = (posOldAllocations[inv.id] ?? '').trim();
          return raw !== '' && raw !== '0' && raw !== '0.0' && raw !== '0.00';
        })
        .map(inv => ({
          invoiceId: inv.id,
          invoiceNumber: inv.invoiceNumber,
          allocatedAmountInput: (posOldAllocations[inv.id] ?? '').trim(),
          balanceDue: inv.balanceDue,
          returnStatus: inv.returnStatus,
        }));

      const newAllocInput = posNewInvoiceAllocInput.trim() || '0.00';
      const oldDueTotalPaise = posOpenCustomerInvoices.reduce((sum, inv) => {
        if (inv.returnStatus === 'full') return sum;
        const d = parseMoneyToPaise(inv.balanceDue) ?? 0;
        return sum + (d > 0 ? d : 0);
      }, 0);
      const combinedPayablePaise = oldDueTotalPaise + totalsPaise.totalPaise;
      const tenderedPaise = parseMoneyToPaise(payment);
      if (
        !pendingAttempt &&
        tenderedPaise !== null &&
        tenderedPaise > combinedPayablePaise
      ) {
        setPosCheckoutError(
          `Received Today (₹${formatPaiseToMoney(tenderedPaise)}) exceeds Total Amount to Pay (₹${formatPaiseToMoney(combinedPayablePaise)}) by ₹${formatPaiseToMoney(tenderedPaise - combinedPayablePaise)}.`
        );
        setPosAmbiguousFailure(false);
        return;
      }

      const validation = buildCombinedCheckoutRequest({
        customerId: cidTrimmed,
        discountPercent: discount,
        maxDiscountPercent: maxPosDiscount,
        paymentMethod: method,
        totalTenderedInput: payment,
        items: cart.map(i => ({ productId: i.product.id, quantity: i.qty })),
        oldInvoiceAllocations: oldAllocEntries,
        newInvoiceAllocatedAmountInput: newAllocInput,
        newInvoiceTotalPaise: totalsPaise.totalPaise,
      });

      if (pendingAttempt) {
        const retryCheck = canRetryCombinedCheckoutAttempt(
          pendingAttempt,
          'payload' in validation ? validation.payload : null,
          { userId: authUser.id, shopId: authShop.id, customerId: cidTrimmed }
        );
        if (!retryCheck.allowed) {
          setPosCheckoutError(retryCheck.reason);
          setPosAmbiguousFailure(true);
          return;
        }
        await executeCombinedCheckoutAttempt(pendingAttempt);
        return;
      }

      if ('error' in validation) {
        setPosCheckoutError(validation.error);
        setPosAmbiguousFailure(false);
        return;
      }

      if (posCombinedStorageError) {
        setPosCheckoutError(posCombinedStorageError);
        return;
      }

      const idemKey = generateIdempotencyKey();
      const numbers = await computeDeterministicCombinedNumbers(authShop.id, cidTrimmed, idemKey);
      const newAttempt: StoredCombinedCheckoutAttempt = {
        userId: String(authUser.id),
        shopId: String(authShop.id),
        customerId: cidTrimmed,
        idempotencyKey: idemKey,
        expectedInvoiceNumber: numbers.expectedInvoiceNumber,
        expectedPaymentNumber: numbers.expectedPaymentNumber,
        payload: validation.payload,
        startedAtMs: Date.now(),
      };
      await executeCombinedCheckoutAttempt(newAttempt);
      return;
    }

    const validation = buildCreateInvoiceRequest({
      customerId: posCustomerMode === 'registered' ? posSelectedCustomerId : null,
      customerName: posCustomerMode === 'walkin' ? customer : undefined,
      customerPhone: posCustomerMode === 'walkin' ? phone : undefined,
      discountPercent: discount,
      paymentMethod: method,
      paidAmountInput: method === 'Credit' ? '' : payment,
      items: cart.map(i => ({ productId: i.product.id, quantity: i.qty })),
      maxDiscountPercent: maxPosDiscount,
    });
    if ('error' in validation) {
      setPosCheckoutError(validation.error);
      setPosAmbiguousFailure(false);
      return;
    }

    invoiceSubmittingRef.current = true;
    setInvoiceSubmitting(true);
    setPosCheckoutError(null);
    setPosAmbiguousFailure(false);
    try {
      const res = await invoicesApi.create(validation.payload);
      const created = mapInvoiceDtoToUi(res.invoice);
      setLastCreatedInvoice(created);
      setModal('pos_invoice_created');
      setCart([]);
      setDiscount(0);
      setPayment('');
      setMethod('Cash');
      setPosSelectedCustomerId('');
      setPosSelectedCustomerCache(null);
      setPosCustomerMode('walkin');
      setCustomer('Walk-in Customer');
      setPhone('');
      void loadPosProducts(search, posProductsPage, category, stockFilter);
      notify(`Invoice ${created.invoiceNumber} created!`);
    } catch (err) {
      if (err instanceof ApiError) {
        setPosAmbiguousFailure(false);
        setPosCheckoutError(formatAuthError(err, 'Unable to create invoice.'));
      } else {
        setPosAmbiguousFailure(true);
        setPosCheckoutError(
          'Connection issue while creating invoice. The result could not be confirmed — please check Invoices before submitting again.'
        );
      }
    } finally {
      invoiceSubmittingRef.current = false;
      setInvoiceSubmitting(false);
    }
  }

  function startCamera() {
    setModal('camera');
  }

  function selectReportTab(tab: string) {
    setReport(tab);
    if (tab === 'Daily sales') {
      setReportDatePreset('today');
      setReportScope('daily');
    } else if (tab === 'Monthly report') {
      setReportDatePreset('this_month');
      setReportScope('monthly');
    } else if (tab === 'Six-month report' || tab === 'Intake & outgoing') {
      setReportDatePreset('scope');
      setReportScope('six_month');
    }
  }

  const filteredProducts = products.filter(
    p =>
      `${p.name} ${p.sku} ${p.barcode} ${p.part} ${p.brand}`.toLowerCase().includes(search.toLowerCase()) &&
      (category === 'All categories' || p.category === category) &&
      (vehicle === 'All manufacturers' || page !== 'Vehicle Compatibility' || p.manufacturer === vehicle) &&
      (!model ||
        page !== 'Vehicle Compatibility' ||
        `${p.model} ${p.year} ${p.variant}`.toLowerCase().includes(model.toLowerCase())) &&
      (stockFilter === 'All stock' ||
        (stockFilter === 'In stock'
          ? p.stock > p.minimum
          : stockFilter === 'Low stock'
          ? p.stock > 0 && p.stock <= p.minimum
          : p.stock === 0))
  );

  function invoiceTable(invoices: Invoice[], compact = false) {
    return (
      <div className="overflow-x-auto">
        <table className="w-full whitespace-nowrap text-left text-sm">
          <thead className="bg-slate-50/90 text-xs font-semibold uppercase tracking-wider text-slate-500">
            <tr>
              {['Invoice ID', 'Customer', 'Amount', 'Mode', 'Status', ...(!compact ? ['Date'] : []), 'Action'].map(
                (h, i) => (
                  <th key={i} className="px-5 py-3.5">
                    {h}
                  </th>
                )
              )}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {invoices.map(i => (
              <tr key={i.id} className="transition-colors hover:bg-slate-50/80">
                <td className="px-5 py-4 font-mono font-bold text-blue-600">#{i.id.replace('INV-', '')}</td>
                <td className="px-5 py-4 font-medium text-slate-800">{i.customer}</td>
                <td className="px-5 py-4 font-bold text-slate-900">{money(i.total)}</td>
                <td className="px-5 py-4 text-slate-600">
                  <span className="rounded-md bg-slate-100 px-2 py-1 text-xs font-medium text-slate-700">
                    {i.method}
                  </span>
                </td>
                <td className="px-5 py-4">
                  <Badge tone={i.returned ? 'red' : i.paid < i.total ? 'amber' : 'green'}>
                    {i.returned ? 'Returned' : i.paid < i.total ? 'Due' : 'Paid'}
                  </Badge>
                </td>
                {!compact && <td className="px-5 py-4 text-xs text-slate-500">{dateLabel(i.date)}</td>}
                <td className="px-5 py-4">
                  <button
                    className="flex h-8 items-center gap-1 rounded-lg px-2.5 text-xs font-semibold text-blue-600 hover:bg-blue-50 hover:text-blue-800 transition"
                    onClick={() => {
                      setSelectedInvoice(i);
                      setModal('invoice');
                    }}
                  >
                    View
                    <Icon name="chevron" className="h-3.5 w-3.5" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!invoices.length && (
          <div className="p-12 text-center text-sm text-slate-500">
            <Icon name="file" className="mx-auto h-8 w-8 text-slate-300" />
            <p className="mt-2 font-medium">No invoice transactions match this view.</p>
          </div>
        )}
      </div>
    );
  }

  function renderDashboard() {
    if (role !== 'Admin / Owner' && role !== 'Viewer') {
      return (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-center text-sm font-semibold text-rose-700">
          You do not have permission to view the dashboard.
        </div>
      );
    }

    const periodLabels: Record<DashboardPeriod, string> = {
      today: 'Today',
      yesterday: 'Yesterday',
      week: 'This week',
    };

    const kpiToneStyles: Record<string, { iconWrap: string; dot: string; noteText: string }> = {
      blue: { iconWrap: 'bg-blue-50 text-blue-600 ring-1 ring-blue-100', dot: 'bg-blue-600', noteText: 'text-slate-500' },
      emerald: { iconWrap: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-100', dot: 'bg-emerald-600', noteText: 'text-emerald-700' },
      slate: { iconWrap: 'bg-slate-100 text-slate-700 ring-1 ring-slate-200/80', dot: 'bg-blue-600', noteText: 'text-slate-500' },
      indigo: { iconWrap: 'bg-indigo-50 text-indigo-600 ring-1 ring-indigo-100', dot: 'bg-indigo-600', noteText: 'text-slate-500' },
      amber: { iconWrap: 'bg-amber-50 text-amber-700 ring-1 ring-amber-200/70', dot: 'bg-amber-500', noteText: 'text-amber-700' },
      rose: { iconWrap: 'bg-rose-50 text-rose-600 ring-1 ring-rose-100', dot: 'bg-rose-500', noteText: 'text-rose-700' },
    };

    const dailyTotal = Number(apiDashboard?.daily_sales.total ?? 0);
    const dailyCount = apiDashboard?.daily_sales.invoice_count ?? 0;
    const monthlyTotal = Number(apiDashboard?.monthly_sales.total ?? 0);
    const monthlyActive = apiDashboard?.monthly_sales.active_invoice_count ?? 0;
    const monthlyReturned = apiDashboard?.monthly_sales.returned_invoice_count ?? 0;
    const activeProductsCount = apiDashboard?.products.active_count ?? 0;
    const totalStockUnits = apiDashboard?.products.total_stock_units ?? 0;
    const stockValuation = Number(apiDashboard?.products.stock_valuation ?? 0);
    const lowCount = apiDashboard?.products.low_stock_count ?? 0;
    const outCount = apiDashboard?.products.out_of_stock_count ?? 0;
    const lowAndOutCount = apiDashboard?.products.low_and_out_count ?? 0;
    const customerOutstanding = Number(apiDashboard?.customer_outstanding.total ?? 0);
    const accountsDue = apiDashboard?.customer_outstanding.accounts_due ?? 0;

    const metrics = [
      {
        label: 'Daily Sales',
        value: money(dailyTotal),
        icon: 'rupee',
        note: `${dailyCount} ${dailyCount === 1 ? 'invoice' : 'invoices'} today`,
        tone: 'blue',
      },
      {
        label: 'Monthly Sales',
        value: money(monthlyTotal),
        icon: 'chart',
        note: `${monthlyActive} active · ${monthlyReturned} ${monthlyReturned === 1 ? 'return' : 'returns'}`,
        tone: 'emerald',
      },
      {
        label: 'Total Products',
        value: activeProductsCount.toLocaleString(),
        icon: 'box',
        note: `${totalStockUnits} units in rack`,
        tone: 'slate',
      },
      {
        label: 'Stock Value',
        value: money(stockValuation),
        icon: 'layers',
        note: 'Cost valuation',
        tone: 'indigo',
      },
      {
        label: 'Low Stock',
        value: String(lowAndOutCount).padStart(2, '0'),
        icon: 'alert',
        note: `${outCount} out · ${lowCount} below min`,
        tone: 'amber',
      },
      {
        label: 'Customer Outstanding',
        value: money(customerOutstanding),
        icon: 'users',
        note: `${accountsDue} ${accountsDue === 1 ? 'account' : 'accounts'} due`,
        tone: customerOutstanding > 0 ? 'rose' : 'slate',
      },
    ];

    const periodRevenue = Number(apiDashboard?.period_metrics.revenue ?? 0);
    const grossProfit = Number(apiDashboard?.period_metrics.gross_profit.known_gross_profit ?? 0);
    const gpComplete = apiDashboard?.period_metrics.gross_profit.is_complete ?? true;
    const gpUnknownCount = apiDashboard?.period_metrics.gross_profit.unknown_cost_items_count ?? 0;
    const topProducts = apiDashboard?.period_metrics.top_products ?? [];
    const series = apiDashboard?.period_metrics.seven_day_series ?? [];
    const days = series.map(entry => ({
      label: new Date(`${entry.date}T00:00:00`).toLocaleDateString('en-IN', { weekday: 'short' }),
      value: Number(entry.sales_total) || 0,
    }));
    const hasTrendSales = days.some(d => d.value > 0);
    const max = Math.max(...days.map(d => d.value), 1);
    const points = days.map((d, i) => `${62 + i * 98},${162 - (d.value / max) * 124}`).join(' ');

    const adequateCount = Math.max(0, activeProductsCount - lowAndOutCount);
    const productDenom = Math.max(activeProductsCount, 1);

    const quickActions = [
      { label: 'New Sale / POS', desc: 'Fast barcode billing', icon: 'bag', dest: 'Billing / POS' },
      { label: 'Barcode Receive', desc: 'Inward stock scan', icon: 'scan', dest: 'Barcode Stock Manager' },
      { label: 'Register Part', desc: 'Add SKU to catalogue', icon: 'plus', dest: 'product' },
      { label: 'View Reports', desc: 'Period reports & CSV', icon: 'chart', dest: 'Reports' },
    ].filter(a => admin || a.dest === 'Reports');

    const recentMovements = apiDashboard?.recent_activity.stock_movements ?? [];
    const recentAudits = apiDashboard?.recent_activity.audit_events ?? [];

    return (
      <div className="space-y-4">
        {/* Date period selector bar (backend-supported: today, yesterday, week) */}
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap gap-1 rounded-lg border border-slate-200/90 bg-white p-1 shadow-2xs" role="tablist" aria-label="Dashboard period filter">
            {(['today', 'yesterday', 'week'] as const).map(pKey => (
              <button
                key={pKey}
                type="button"
                role="tab"
                aria-selected={apiDashboardPeriod === pKey}
                onClick={() => setApiDashboardPeriod(pKey)}
                className={`min-h-8 rounded-md px-3 text-xs font-semibold transition-all cursor-pointer ${
                  apiDashboardPeriod === pKey
                    ? 'bg-blue-600 text-white shadow-2xs'
                    : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                {periodLabels[pKey]}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2 rounded-lg border border-slate-200/90 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 shadow-2xs">
            <Icon name="calendar" className="h-3.5 w-3.5 text-blue-600" />
            <span>
              {new Date().toLocaleDateString('en-IN', { day: 'numeric', month: 'long', year: 'numeric' })}
            </span>
          </div>
        </div>

        {apiDashboardError && (
          <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
            <span>{apiDashboardError}</span>
            <button
              type="button"
              onClick={() => void loadApiDashboard()}
              className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
            >
              Retry
            </button>
          </div>
        )}

        {apiDashboardLoading && (
          <div role="status" className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-medium text-slate-500">
            Loading dashboard metrics...
          </div>
        )}

        {/* Six-Card KPI Metrics Strip */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 md:grid-cols-3 xl:grid-cols-6">
          {metrics.map(m => {
            const st = kpiToneStyles[m.tone] || kpiToneStyles.slate;
            return (
              <div
                key={m.label}
                className="flex flex-col justify-between rounded-xl border border-slate-200/90 bg-white p-3.5 shadow-2xs transition-all hover:border-slate-300/90 hover:shadow-xs"
              >
                <div className="flex min-h-7 items-start justify-between gap-1.5">
                  <p className="text-[10px] font-bold uppercase tracking-[0.04em] leading-snug text-slate-500">
                    {m.label}
                  </p>
                  <span
                    className={`flex h-6 w-6 shrink-0 items-center justify-center rounded-md ${st.iconWrap}`}
                  >
                    <Icon name={m.icon} className="h-3.5 w-3.5" />
                  </span>
                </div>
                <p className="mt-1.5 font-mono text-[22px] font-bold leading-tight tracking-tight text-slate-900 tabular-nums">
                  {m.value}
                </p>
                <p className={`mt-2 flex items-center gap-1.5 text-[11px] font-medium ${st.noteText}`}>
                  <span className={`h-1.5 w-1.5 shrink-0 rounded-full ${st.dot}`} />
                  <span className="truncate">{m.note}</span>
                </p>
              </div>
            );
          })}
        </div>

        {/* Analytics Row: Sales Trend & Inventory Health */}
        <div className="grid gap-4 lg:grid-cols-[minmax(0,1.55fr)_minmax(0,1fr)] xl:grid-cols-[minmax(0,1fr)_370px]">
          <section className="min-w-0 flex flex-col rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-100 px-5 py-3.5">
              <div>
                <h2 className="text-sm font-bold tracking-tight text-slate-900">Sales Trend</h2>
                <p className="mt-0.5 text-[11px] text-slate-500">7-day revenue performance across selected window</p>
              </div>
              <div className="flex flex-wrap items-center gap-5">
                <div>
                  <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Period Revenue</p>
                  <p className="font-mono text-sm font-bold text-slate-900 tabular-nums">{money(periodRevenue)}</p>
                </div>
                <div className="border-l border-slate-200 pl-5">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Known Gross Profit</p>
                  <p className="font-mono text-sm font-bold text-emerald-600 tabular-nums">{money(grossProfit)}</p>
                  {!gpComplete && (
                    <p className="text-[10px] text-amber-600">{gpUnknownCount} item(s) missing cost</p>
                  )}
                </div>
                <Badge tone="blue">{periodLabels[apiDashboardPeriod]}</Badge>
              </div>
            </div>
            <div className="px-4 pb-3 pt-2">
              {!hasTrendSales || days.length === 0 ? (
                <div className="flex h-[192px] flex-col items-center justify-center rounded-lg border border-dashed border-slate-200/80 bg-slate-50/50 px-4 text-center">
                  <Icon name="chart" className="h-7 w-7 text-slate-300" />
                  <p className="mt-2 text-xs font-semibold text-slate-700">No sales recorded in this period.</p>
                  <p className="mt-0.5 text-[11px] text-slate-500">
                    Completed invoices for the selected window will populate this trend.
                  </p>
                </div>
              ) : (
                <svg
                  viewBox="0 0 680 198"
                  className="h-[192px] w-full overflow-visible"
                  role="img"
                  aria-label={`Sales for the last seven days. Total selected revenue ${money(periodRevenue)}`}
                >
                  <defs>
                    <linearGradient id="area-grad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#2563eb" stopOpacity="0.18" />
                      <stop offset="100%" stopColor="#2563eb" stopOpacity="0.0" />
                    </linearGradient>
                  </defs>
                  {[0, 1, 2, 3].map(i => (
                    <g key={i}>
                      <line x1="56" y1={38 + i * 41.3} x2="660" y2={38 + i * 41.3} stroke="#f1f5f9" strokeDasharray="3 3" />
                      <text x="0" y={42 + i * 41.3} fontSize="10.5" fill="#94a3b8" className="font-mono">
                        {money(max * (1 - i / 3))}
                      </text>
                    </g>
                  ))}
                  <polygon points={`62,164 ${points} 650,164`} fill="url(#area-grad)" />
                  <polyline
                    points={points}
                    fill="none"
                    stroke="#2563eb"
                    strokeWidth="2.75"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                  {days.map((d, i) => (
                    <g key={i}>
                      <circle cx={62 + i * 98} cy={162 - (d.value / max) * 124} r="4.5" fill="#fff" stroke="#2563eb" strokeWidth="2.25" />
                      <text x={62 + i * 98} y="188" textAnchor="middle" fontSize="11" fontWeight="500" fill="#64748b">
                        {d.label}
                      </text>
                    </g>
                  ))}
                </svg>
              )}
            </div>
          </section>

          <section className="min-w-0 flex flex-col justify-between rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3.5">
              <div>
                <h2 className="text-sm font-bold tracking-tight text-slate-900">Inventory Health</h2>
                <p className="mt-0.5 text-[11px] text-slate-500">Real-time stock ratio</p>
              </div>
              <button
                type="button"
                onClick={() => navigate('Inventory')}
                className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:text-blue-800 hover:underline cursor-pointer"
              >
                Inspect Inventory <Icon name="chevron" className="h-3.5 w-3.5" />
              </button>
            </div>

            <div className="flex flex-col gap-4 px-5 py-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="relative mx-auto shrink-0 sm:mx-0">
                <svg viewBox="0 0 120 120" className="h-32 w-32" role="img" aria-label="Inventory health donut chart">
                  <circle cx="60" cy="60" r="46" fill="none" stroke="#f1f5f9" strokeWidth="12" />
                  {[
                    { v: adequateCount, c: '#2563eb', o: 0 },
                    { v: lowCount, c: '#f59e0b', o: adequateCount },
                    { v: outCount, c: '#ef4444', o: activeProductsCount - outCount },
                  ]
                    .filter(s => s.v > 0)
                    .map(s => (
                      <circle
                        key={s.c}
                        cx="60"
                        cy="60"
                        r="46"
                        fill="none"
                        stroke={s.c}
                        strokeWidth="12"
                        strokeDasharray={`${(s.v / productDenom) * 289} 289`}
                        strokeDashoffset={(-s.o / productDenom) * 289}
                        transform="rotate(-90 60 60)"
                        strokeLinecap={s.v === productDenom ? 'butt' : 'round'}
                      />
                    ))}
                  <text x="60" y="57" textAnchor="middle" fontSize="22" fontWeight="800" fill="#0f172a">
                    {activeProductsCount}
                  </text>
                  <text x="60" y="72" textAnchor="middle" fontSize="10" fontWeight="600" fill="#64748b" className="uppercase tracking-wider">
                    SKUs
                  </text>
                </svg>
              </div>

              <div className="min-w-0 flex-1 space-y-2.5">
                {[
                  ['Adequate Stock', adequateCount, 'bg-blue-600'],
                  ['Low Stock Alert', lowCount, 'bg-amber-500'],
                  ['Out of Stock', outCount, 'bg-red-500'],
                ].map(([label, val, dotColor]) => (
                  <div key={label as string} className="flex items-center justify-between text-xs text-slate-600">
                    <span className="flex items-center gap-2">
                      <span className={`h-2 w-2 rounded-full ${dotColor}`} />
                      <span>{label}</span>
                    </span>
                    <strong className="font-mono font-bold text-slate-800 tabular-nums">{val} items</strong>
                  </div>
                ))}
              </div>
            </div>
          </section>
        </div>

        {/* Bottom Operations Grid: Recent Activity, Fast-Moving Spares, Quick Actions */}
        <div className="grid gap-4 lg:grid-cols-2 xl:grid-cols-[minmax(0,1.62fr)_minmax(0,1fr)_236px]">
          <section className="min-w-0 flex flex-col rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3.5">
              <div>
                <h2 className="text-sm font-bold tracking-tight text-slate-900">Recent Stock &amp; Shop Activity</h2>
                <p className="mt-0.5 text-[11px] text-slate-500">Latest server-recorded stock movements</p>
              </div>
              {admin && (
                <button
                  type="button"
                  className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:text-blue-800 hover:underline cursor-pointer"
                  onClick={() => navigate('Invoices')}
                >
                  View invoices <Icon name="chevron" className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
            <div className="flex-1 overflow-x-auto">
              <table className="w-full whitespace-nowrap text-left text-xs">
                <thead className="bg-slate-50/90 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="pl-4 pr-2 py-2.5">Code</th>
                    <th className="min-w-[130px] px-2.5 py-2.5">Part</th>
                    <th className="px-2.5 py-2.5">Type</th>
                    <th className="px-2.5 py-2.5 text-right">Qty</th>
                    <th className="pl-2 pr-4 py-2.5">Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {recentMovements.map(m => {
                    const meta = formatMovementKindMeta(m.movement_kind);
                    return (
                      <tr key={m.id} className="transition-colors hover:bg-slate-50/80">
                        <td className="pl-4 pr-2 py-2.5 font-mono font-bold text-blue-600">{m.movement_code}</td>
                        <td className="min-w-[130px] px-2.5 py-2.5 font-medium text-slate-800">
                          {m.product_name || `Product #${m.product_id}`}
                        </td>
                        <td className="px-2.5 py-2.5">
                          <Badge tone={meta.tone}>{meta.label}</Badge>
                        </td>
                        <td className="px-2.5 py-2.5 text-right font-mono font-bold text-slate-900 tabular-nums">
                          {m.quantity > 0 ? `+${m.quantity}` : m.quantity}
                        </td>
                        <td className="pl-2 pr-4 py-2.5 text-slate-600">{m.reason}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {!recentMovements.length && !recentAudits.length && (
                <div className="p-8 text-center text-xs text-slate-500">
                  <Icon name="file" className="mx-auto h-7 w-7 text-slate-300" />
                  <p className="mt-2 font-medium">No recent activity recorded yet.</p>
                </div>
              )}
            </div>
          </section>

          <section className="min-w-0 flex flex-col rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex items-center justify-between border-b border-slate-100 px-5 py-3.5">
              <div>
                <h2 className="text-sm font-bold tracking-tight text-slate-900">Fast-Moving Spares</h2>
                <p className="mt-0.5 text-[11px] text-slate-500">Ranked by volume sold ({periodLabels[apiDashboardPeriod]})</p>
              </div>
              <span className="text-[11px] font-medium text-slate-400">By volume</span>
            </div>
            <div className="flex flex-1 flex-col divide-y divide-slate-100">
              {topProducts.length > 0 ? (
                topProducts.map((p, i) => (
                  <div key={p.product_id} className="flex items-center gap-3 px-4 py-3 hover:bg-slate-50/60 transition">
                    <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-100 font-mono text-[11px] font-bold text-slate-600">
                      {i + 1}
                    </span>
                    <div className="min-w-0 flex-1">
                      <p className="truncate text-xs font-bold text-slate-900">{p.product_name}</p>
                      <p className="truncate font-mono text-[11px] text-slate-500">{p.sku}</p>
                    </div>
                    <div className="shrink-0 text-right">
                      <p className="font-mono text-xs font-bold text-slate-900 tabular-nums">{money(Number(p.revenue))}</p>
                      <p className="text-[11px] font-medium text-emerald-600">{p.units_sold} units sold</p>
                    </div>
                  </div>
                ))
              ) : (
                <div className="flex flex-1 items-center justify-center p-8 text-center text-xs text-slate-500">
                  No product sales recorded in this period.
                </div>
              )}
            </div>
          </section>

          <section className="min-w-0 flex flex-col rounded-xl border border-slate-200/90 bg-white shadow-2xs lg:col-span-2 xl:col-span-1">
            <div className="border-b border-slate-100 px-5 py-3.5">
              <h2 className="text-sm font-bold tracking-tight text-slate-900">Quick Actions</h2>
              <p className="mt-0.5 text-[11px] text-slate-500">Shortcuts for floor workflows</p>
            </div>
            <div className="flex flex-1 flex-col justify-between gap-2.5 p-3.5">
              {quickActions.map(actionItem => (
                <button
                  key={actionItem.label}
                  type="button"
                  className="group flex w-full items-center gap-3 rounded-lg border border-slate-200/90 bg-slate-50/50 px-3 py-2.5 text-left transition-all hover:border-blue-500/40 hover:bg-blue-50/50 cursor-pointer"
                  onClick={() => {
                    if (actionItem.dest === 'product') {
                      setDraft({ ...blankProduct });
                      setModal('product');
                    } else {
                      navigate(actionItem.dest);
                    }
                  }}
                >
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-blue-600 ring-1 ring-blue-100 group-hover:bg-blue-600 group-hover:text-white transition-colors">
                    <Icon name={actionItem.icon} className="h-4 w-4" />
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-xs font-bold text-slate-800 group-hover:text-blue-700">{actionItem.label}</p>
                    <p className="truncate text-[11px] text-slate-500">{actionItem.desc}</p>
                  </div>
                  <Icon name="chevron" className="h-3.5 w-3.5 shrink-0 text-slate-400 group-hover:text-blue-600" />
                </button>
              ))}
            </div>
          </section>
        </div>
      </div>
    );
  }

  function renderProducts() {
    if (page === 'Products') {
      const hasActiveFilters = Boolean(
        search.trim() || category !== 'All categories' || stockFilter !== 'All stock'
      );
      const categories = Array.from(
        new Set([
          'All categories',
          ...catalogueOptions.categories,
          ...apiProducts.map(p => p.category).filter(Boolean),
          ...(category !== 'All categories' ? [category] : []),
        ])
      );

      return (
        <div className="space-y-4">
          {/* Search, Filters & 7-Column Catalogue Table */}
          <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex flex-col gap-2.5 border-b border-slate-100 p-4 sm:flex-row sm:flex-wrap sm:items-center">
              <div className="relative min-w-0 flex-1 sm:min-w-60">
                <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  aria-label="Search catalogue"
                  className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder="Search by name, SKU, barcode, brand or part number..."
                />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Filter category"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                  value={category}
                  onChange={e => setCategory(e.target.value)}
                >
                  {categories.map(x => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
                <select
                  aria-label="Filter stock"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                  value={stockFilter}
                  onChange={e => setStockFilter(e.target.value)}
                >
                  {['All stock', 'Low stock', 'Out of stock'].map(x => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
                {hasActiveFilters && (
                  <button
                    type="button"
                    className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition cursor-pointer"
                    onClick={() => {
                      setSearch('');
                      setCategory('All categories');
                      setStockFilter('All stock');
                    }}
                  >
                    <Icon name="close" className="h-3.5 w-3.5" />
                    Reset
                  </button>
                )}
              </div>
            </div>

            {apiProductsError && (
              <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
                <span>{apiProductsError}</span>
                <button
                  type="button"
                  onClick={() => void loadApiProducts()}
                  className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                >
                  Retry
                </button>
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full whitespace-nowrap text-left text-xs">
                <thead className="bg-slate-50/90 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Product / Part Name</th>
                    <th className="px-3.5 py-3">SKU / Part Number</th>
                    <th className="px-3.5 py-3">Brand / Category</th>
                    <th className="px-3.5 py-3 text-right">Selling Price</th>
                    <th className="px-3.5 py-3 text-right">Current Stock</th>
                    <th className="px-3.5 py-3">Minimum Stock / Status</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {apiProducts.map(p => {
                    const isEmpty = p.stock === 0;
                    const isLow = p.stock > 0 && p.stock <= p.minimum;
                    return (
                      <tr key={p.id} className="transition-colors hover:bg-slate-50/75">
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-3">
                            <ProductMark category={p.category} />
                            <div className="min-w-0">
                              <p className="text-xs font-bold text-slate-900">{p.name}</p>
                              <p className="mt-0.5 font-mono text-[11px] text-slate-400">
                              </p>
                            </div>
                          </div>
                        </td>
                        <td className="px-3.5 py-3 font-mono">
                          <p className="font-semibold text-slate-800">{p.sku}</p>
                          <p className="mt-0.5 text-[11px] text-slate-500">{p.part || '—'}</p>
                        </td>
                        <td className="px-3.5 py-3">
                          <p className="font-semibold text-slate-800">{p.brand}</p>
                          <p className="mt-0.5 text-[11px] text-slate-500">{p.category}</p>
                        </td>
                        <td className="px-3.5 py-3 text-right font-mono text-xs font-bold text-slate-900 tabular-nums">
                          {money(p.price)}
                        </td>
                        <td className="px-3.5 py-3 text-right font-mono text-xs font-bold text-slate-900 tabular-nums">
                          {p.stock} units
                        </td>
                        <td className="px-3.5 py-3">
                          <div className="flex items-center gap-2">
                            <Badge tone={isEmpty ? 'red' : isLow ? 'amber' : 'green'}>
                              {isEmpty ? 'Out of stock' : isLow ? 'Low stock' : 'In stock'}
                            </Badge>
                            <span className="font-mono text-[11px] text-slate-500">Min {p.minimum}</span>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="inline-flex items-center justify-end gap-1">
                            <button
                              type="button"
                              className="rounded-md px-2 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition cursor-pointer"
                              onClick={() => {
                                setDraft(p);
                                setModal('details');
                              }}
                            >
                              Details
                            </button>
                            {admin && (
                              <button
                                type="button"
                                className="rounded-md px-2 py-1 text-xs font-bold text-blue-600 hover:bg-blue-50 hover:text-blue-800 transition cursor-pointer"
                                onClick={() => {
                                  setProductFormError(null);
                                  setDraft({ ...p });
                                  setModal('product');
                                }}
                              >
                                Edit
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>

              {apiProductsLoading && !apiProducts.length && (
                <div className="px-6 py-10 text-center text-xs text-slate-500" role="status">
                  Loading products...
                </div>
              )}

              {!apiProductsLoading && !apiProductsError && !apiProducts.length && (
                <div className="px-6 py-12 text-center text-xs text-slate-500">
                  {apiProductsPagination.total === 0 && !hasActiveFilters ? (
                    <>
                      <p className="text-sm font-semibold text-slate-700">No spare parts added yet</p>
                      <p className="mt-1">Registered spare parts will appear here once added to your catalogue.</p>
                      {admin && (
                        <button
                          type="button"
                          className={`${primary} mt-4 min-h-8 rounded-lg px-3.5 text-xs`}
                          onClick={() => {
                            setProductFormError(null);
                            setDraft({ ...blankProduct });
                            setModal('product');
                          }}
                        >
                          <Icon name="plus" />
                          Add First Part
                        </button>
                      )}
                    </>
                  ) : (
                    <>
                      <Icon name="search" className="mx-auto h-7 w-7 text-slate-300" />
                      <p className="mt-2 font-semibold text-slate-700">No matching spare parts found</p>
                      <p className="mt-0.5">Adjust your search term or clear category and stock filters.</p>
                    </>
                  )}
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-3 text-xs text-slate-500">
              <span>
                Showing <strong className="font-mono text-slate-700">{apiProducts.length}</strong> of{' '}
                <strong className="font-mono text-slate-700">{apiProductsPagination.total}</strong> active parts
              </span>
              <div className="flex items-center gap-2">
                {hasActiveFilters && <span className="text-[11px] text-blue-600 font-medium">Filters active</span>}
                {apiProductsPagination.pages > 1 && (
                  <div className="inline-flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={apiProductsPage <= 1 || apiProductsLoading}
                      onClick={() => setApiProductsPage(p => Math.max(1, p - 1))}
                      className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                    >
                      Previous
                    </button>
                    <span className="font-mono text-[11px] text-slate-600">
                      Page {apiProductsPagination.page} of {apiProductsPagination.pages}
                    </span>
                    <button
                      type="button"
                      disabled={apiProductsPage >= apiProductsPagination.pages || apiProductsLoading}
                      onClick={() => setApiProductsPage(p => Math.min(apiProductsPagination.pages, p + 1))}
                      className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                    >
                      Next
                    </button>
                  </div>
                )}
              </div>
            </div>
          </section>
        </div>
      );
    }

    if (page === 'Inventory') {
      const hasActiveFilters = Boolean(
        search.trim() || category !== 'All categories' || stockFilter !== 'All stock'
      );
      const categories = Array.from(
        new Set([
          'All categories',
          ...catalogueOptions.categories,
          ...apiInventory.map(p => p.category).filter(Boolean),
          ...(category !== 'All categories' ? [category] : []),
        ])
      );

      return (
        <div className="space-y-4">
          {/* A. Stock Overview Summary Cards */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3 shadow-2xs">
              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Low Stock Items</p>
              <p className={`mt-1 font-mono text-xl font-bold tabular-nums ${apiInventorySummary.low_stock_count ? 'text-amber-600' : 'text-slate-900'}`}>
                {apiInventorySummary.low_stock_count}
              </p>
            </div>
            <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3 shadow-2xs">
              <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Out of Stock Items</p>
              <p className={`mt-1 font-mono text-xl font-bold tabular-nums ${apiInventorySummary.out_of_stock_count ? 'text-rose-600' : 'text-slate-900'}`}>
                {apiInventorySummary.out_of_stock_count}
              </p>
            </div>
            {admin ? (
              <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3 shadow-2xs">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Total Stock Valuation</p>
                <p className="mt-1 font-mono text-xl font-bold text-slate-900 tabular-nums">
                  {apiInventorySummary.total_valuation !== undefined
                    ? money(Number(apiInventorySummary.total_valuation))
                    : '—'}
                </p>
              </div>
            ) : (
              <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3 shadow-2xs">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Active Inventory Items</p>
                <p className="mt-1 font-mono text-xl font-bold text-slate-900 tabular-nums">
                  {apiInventorySummary.total_active_items}
                </p>
              </div>
            )}
          </div>

          {/* B & C. Search, Filters & Stock Monitoring Table */}
          <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex flex-col gap-2.5 border-b border-slate-100 p-4 sm:flex-row sm:flex-wrap sm:items-center">
              <div className="relative min-w-0 flex-1 sm:min-w-60">
                <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  aria-label="Search inventory"
                  className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder="Search by name, SKU, barcode, brand or part number..."
                />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Filter category"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                  value={category}
                  onChange={e => setCategory(e.target.value)}
                >
                  {categories.map(x => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
                <select
                  aria-label="Filter stock"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                  value={stockFilter}
                  onChange={e => setStockFilter(e.target.value)}
                >
                  {['All stock', 'In stock', 'Low stock', 'Out of stock'].map(x => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
                {hasActiveFilters && (
                  <button
                    type="button"
                    className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition cursor-pointer"
                    onClick={() => {
                      setSearch('');
                      setCategory('All categories');
                      setStockFilter('All stock');
                    }}
                  >
                    <Icon name="close" className="h-3.5 w-3.5" />
                    Reset Filters
                  </button>
                )}
              </div>
            </div>

            {apiInventoryError && (
              <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
                <span>{apiInventoryError}</span>
                <button
                  type="button"
                  onClick={() => void loadApiInventory()}
                  className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                >
                  Retry
                </button>
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full whitespace-nowrap text-left text-xs">
                <thead className="bg-slate-50/90 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Product / Part Name</th>
                    <th className="px-3 py-3">SKU / Part Number</th>
                    <th className="px-3 py-3">Brand / Category</th>
                    <th className="px-3 py-3 text-right">Current Quantity</th>
                    <th className="px-3 py-3 text-right">Minimum Stock</th>
                    <th className="px-3 py-3">Stock Status</th>
                    <th className="px-3 py-3">Rack / Bin</th>
                    <th className="px-4 py-3 text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {apiInventory.map(p => {
                    const isEmpty = p.stockStatus === 'out_of_stock' || p.stock === 0;
                    const isLow = p.stockStatus === 'low_stock' || (p.stock > 0 && p.stock <= p.minimum);
                    return (
                      <tr key={p.id} className="transition-colors hover:bg-slate-50/75">
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-3">
                            <ProductMark category={p.category} />
                            <div className="min-w-0">
                              <p className="text-xs font-bold text-slate-900">{p.name}</p>
                              <p className="mt-0.5 font-mono text-[11px] text-slate-400">{p.barcode}</p>
                            </div>
                          </div>
                        </td>
                        <td className="px-3 py-3 font-mono">
                          <p className="font-semibold text-slate-800">{p.sku}</p>
                          <p className="mt-0.5 text-[11px] text-slate-500">{p.part || '—'}</p>
                        </td>
                        <td className="px-3 py-3">
                          <p className="font-semibold text-slate-800">{p.brand}</p>
                          <p className="mt-0.5 text-[11px] text-slate-500">{p.category}</p>
                        </td>
                        <td className="px-3 py-3 text-right font-mono text-xs font-bold text-slate-900 tabular-nums">
                          {p.stock} units
                        </td>
                        <td className="px-3 py-3 text-right font-mono text-xs text-slate-600 tabular-nums">
                          {p.minimum} units
                        </td>
                        <td className="px-3 py-3">
                          <Badge tone={isEmpty ? 'red' : isLow ? 'amber' : 'green'}>
                            {isEmpty ? 'Out of Stock' : isLow ? 'Low Stock' : 'In Stock'}
                          </Badge>
                        </td>
                        <td className="px-3 py-3">
                          <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                            {p.rack || 'N/A'}
                          </span>
                        </td>
                        <td className="px-4 py-3 text-right">
                          <div className="inline-flex items-center justify-end gap-1">
                            <button
                              type="button"
                              className="rounded-md px-2 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition cursor-pointer"
                              onClick={() => {
                                setDraft(p);
                                setModal('details');
                              }}
                            >
                              Details
                            </button>
                            {admin && (
                              <>
                                <button
                                  type="button"
                                  className="rounded-md px-2 py-1 text-xs font-bold text-blue-600 hover:bg-blue-50 hover:text-blue-800 transition cursor-pointer"
                                  onClick={() => {
                                    setAdjustError(null);
                                    setAdjustReason('Manual Inventory Adjustment');
                                    setFound(p);
                                    setQty(1);
                                    setModal('adjust');
                                  }}
                                >
                                  Adjust
                                </button>
                                <button
                                  type="button"
                                  className="rounded-md bg-blue-50 px-2 py-1 text-xs font-bold text-blue-700 hover:bg-blue-100 transition cursor-pointer"
                                  onClick={() => {
                                    setAdjustError(null);
                                    setFound(p);
                                    setPage('Barcode Stock Manager');
                                  }}
                                >
                                  Intake
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>

              {apiInventoryLoading && !apiInventory.length && (
                <div className="px-6 py-10 text-center text-xs text-slate-500" role="status">
                  Loading inventory...
                </div>
              )}

              {!apiInventoryLoading && !apiInventoryError && !apiInventory.length && (
                <div className="px-6 py-12 text-center text-xs text-slate-500">
                  <Icon name="search" className="mx-auto h-7 w-7 text-slate-300" />
                  <p className="mt-2 font-semibold text-slate-700">No inventory items match the current filters</p>
                  <p className="mt-0.5">Adjust your search or reset category and stock-status filters.</p>
                </div>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-3 text-xs text-slate-500">
              <span>
                Monitoring <strong className="font-mono text-slate-700">{apiInventory.length}</strong> of{' '}
                <strong className="font-mono text-slate-700">{apiInventoryPagination.total}</strong> active inventory items
              </span>
              <div className="flex items-center gap-2">
                {hasActiveFilters && <span className="font-medium text-blue-600">Filters active</span>}
                {apiInventoryPagination.pages > 1 && (
                  <div className="inline-flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={apiInventoryPage <= 1 || apiInventoryLoading}
                      onClick={() => setApiInventoryPage(p => Math.max(1, p - 1))}
                      className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                    >
                      Previous
                    </button>
                    <span className="font-mono text-[11px] text-slate-600">
                      Page {apiInventoryPagination.page} of {apiInventoryPagination.pages}
                    </span>
                    <button
                      type="button"
                      disabled={apiInventoryPage >= apiInventoryPagination.pages || apiInventoryLoading}
                      onClick={() => setApiInventoryPage(p => Math.min(apiInventoryPagination.pages, p + 1))}
                      className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                    >
                      Next
                    </button>
                  </div>
                )}
              </div>
            </div>
          </section>

          {/* D. Backend Stock Movement History */}
          <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3.5">
              <div>
                <h2 className="text-sm font-bold tracking-tight text-slate-900">Stock Movement History</h2>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Server-recorded inventory movements across sales, intake, purchases, returns, and adjustments
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <select
                  aria-label="Filter movement kind"
                  className={`${input} min-h-8 rounded-lg px-2.5 py-1 text-xs`}
                  value={apiMovementsKindFilter}
                  onChange={e => setApiMovementsKindFilter(e.target.value as '' | MovementKind)}
                >
                  <option value="">All movement types</option>
                  <option value="adjustment_in">Stock In</option>
                  <option value="adjustment_out">Adjustment Out</option>
                  <option value="restock">Barcode Intake</option>
                  <option value="purchase">Purchase</option>
                  <option value="sale">Sale</option>
                  <option value="return">Return</option>
                  <option value="initial">Initial Stock</option>
                </select>
                {admin && (
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 text-xs font-semibold text-blue-600 hover:text-blue-800 hover:underline cursor-pointer"
                    onClick={() => navigate('Activity Logs')}
                  >
                    Activity Logs <Icon name="chevron" className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>
            </div>

            {apiMovementsError && (
              <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
                <span>{apiMovementsError}</span>
                <button
                  type="button"
                  onClick={() => void loadApiMovements()}
                  className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                >
                  Retry
                </button>
              </div>
            )}

            {apiMovementsLoading && !apiMovements.length ? (
              <div className="p-8 text-center text-xs text-slate-500" role="status">
                Loading stock movements...
              </div>
            ) : apiMovements.length ? (
              <div className="divide-y divide-slate-100">
                {apiMovements.map(m => {
                  const kindMeta = formatMovementKindMeta(m.movementKind);
                  return (
                    <div key={m.id} className="flex flex-wrap items-center justify-between gap-3 px-5 py-3 text-xs hover:bg-slate-50/60 transition">
                      <div className="flex min-w-0 flex-1 items-center gap-3">
                        <Badge tone={kindMeta.tone}>{kindMeta.label}</Badge>
                        <div className="min-w-0">
                          <p className="truncate font-semibold text-slate-900">{m.product}</p>
                          <p className="truncate text-[11px] text-slate-500">
                            {m.reason} · <span className="font-mono">{m.movementCode}</span>
                            {m.referenceType ? ` · ${m.referenceType}` : ''}
                          </p>
                        </div>
                      </div>
                      <div className="flex items-center gap-4 shrink-0">
                        <span className="font-mono text-[11px] text-slate-400">
                          {m.date ? new Date(m.date).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' }) : '—'} · {m.actorRole}
                        </span>
                        <span
                          className={`min-w-12 rounded-md px-2 py-0.5 text-center font-mono text-xs font-bold tabular-nums ${
                            m.quantity >= 0 ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
                          }`}
                        >
                          {m.quantity > 0 ? `+${m.quantity}` : m.quantity}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : !apiMovementsError ? (
              <div className="p-8 text-center text-xs text-slate-500">
                No stock movements recorded yet.
              </div>
            ) : null}

            {apiMovementsPagination.pages > 1 && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-2.5 text-xs text-slate-500">
                <span>
                  Showing <strong className="font-mono text-slate-700">{apiMovements.length}</strong> of{' '}
                  <strong className="font-mono text-slate-700">{apiMovementsPagination.total}</strong> movements
                </span>
                <div className="inline-flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={apiMovementsPage <= 1 || apiMovementsLoading}
                    onClick={() => setApiMovementsPage(p => Math.max(1, p - 1))}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                  >
                    Previous
                  </button>
                  <span className="font-mono text-[11px] text-slate-600">
                    Page {apiMovementsPagination.page} of {apiMovementsPagination.pages}
                  </span>
                  <button
                    type="button"
                    disabled={apiMovementsPage >= apiMovementsPagination.pages || apiMovementsLoading}
                    onClick={() => setApiMovementsPage(p => Math.min(apiMovementsPagination.pages, p + 1))}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </section>
        </div>
      );
    }

    // Vehicle Compatibility lookup workspace
    const hasActiveCompatFilters = Boolean(
      search.trim() ||
        category !== 'All categories' ||
        stockFilter !== 'All stock' ||
        vehicle !== 'All manufacturers' ||
        model.trim()
    );
    const manufacturers = Array.from(
      new Set([
        'All manufacturers',
        ...catalogueOptions.manufacturers,
        ...apiProducts.map(p => p.manufacturer).filter(Boolean),
        ...(vehicle !== 'All manufacturers' ? [vehicle] : []),
      ])
    );
    const categories = Array.from(
      new Set([
        'All categories',
        ...catalogueOptions.categories,
        ...apiProducts.map(p => p.category).filter(Boolean),
        ...(category !== 'All categories' ? [category] : []),
      ])
    );
    const scopedManufacturerProducts =
      vehicle === 'All manufacturers' ? apiProducts : apiProducts.filter(p => p.manufacturer === vehicle);
    const vehicleModelSuggestions = Array.from(
      new Set([
        ...catalogueOptions.fitmentSuggestions,
        ...scopedManufacturerProducts.flatMap(p => [p.model, p.year, p.variant]).filter(Boolean),
      ])
    );

    const resetCompatFilters = () => {
      setSearch('');
      setCategory('All categories');
      setStockFilter('All stock');
      setVehicle('All manufacturers');
      setModel('');
    };

    return (
      <div className="space-y-4">
        {/* A. Dedicated Vehicle Fitment Search & Filter Area */}
        <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white p-4 shadow-2xs">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-bold tracking-tight text-slate-900">Vehicle Fitment Filter</h2>
              <p className="mt-0.5 text-[11px] text-slate-500">
                Narrow down compatible genuine spares by make, model, year, variant, or part number
              </p>
            </div>
            <div className="flex items-center gap-2">
              <span className="rounded-md bg-slate-100 px-2.5 py-1 font-mono text-[11px] font-semibold text-slate-700">
                {apiProducts.length} of {apiProductsPagination.total} matching parts
              </span>
              {hasActiveCompatFilters && (
                <button
                  type="button"
                  className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-2.5 text-xs font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition cursor-pointer"
                  onClick={resetCompatFilters}
                >
                  <Icon name="close" className="h-3.5 w-3.5" />
                  Reset Filters
                </button>
              )}
            </div>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <Field label="Vehicle Manufacturer">
              <select
                aria-label="Vehicle Manufacturer"
                className={`${input} min-h-9 rounded-lg px-3 py-1.5 text-xs`}
                value={vehicle}
                onChange={e => setVehicle(e.target.value)}
              >
                {manufacturers.map(v => (
                  <option key={v}>{v}</option>
                ))}
              </select>
            </Field>

            <Field label="Model / Year / Variant">
              <input
                aria-label="Model, year or variant filter"
                list="compat-fitment-options"
                className={`${input} min-h-9 rounded-lg px-3 py-1.5 text-xs`}
                placeholder="e.g. Activa 6G, Classic 350, 2020–2026..."
                value={model}
                onChange={e => setModel(e.target.value)}
              />
              <datalist id="compat-fitment-options">
                {vehicleModelSuggestions.map(opt => (
                  <option key={opt} value={opt} />
                ))}
              </datalist>
            </Field>

            <Field label="Part Search">
              <div className="relative">
                <Icon name="search" className="absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400" />
                <input
                  aria-label="Search compatible parts"
                  className={`${input} min-h-9 rounded-lg pl-8 pr-3 py-1.5 text-xs`}
                  placeholder="Name, SKU, OEM part no., brand..."
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                />
              </div>
            </Field>

            <div className="grid grid-cols-2 gap-2">
              <Field label="Category">
                <select
                  aria-label="Filter category"
                  className={`${input} min-h-9 rounded-lg px-2.5 py-1.5 text-xs`}
                  value={category}
                  onChange={e => setCategory(e.target.value)}
                >
                  {categories.map(x => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </Field>
              <Field label="Stock">
                <select
                  aria-label="Filter stock"
                  className={`${input} min-h-9 rounded-lg px-2.5 py-1.5 text-xs`}
                  value={stockFilter}
                  onChange={e => setStockFilter(e.target.value)}
                >
                  {['All stock', 'In stock', 'Low stock', 'Out of stock'].map(x => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </Field>
            </div>
          </div>
        </section>

        {/* B. Compatible Parts Results Table (8 Prioritized Columns, No Unit Cost) */}
        <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
          {apiProductsError && (
            <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
              <span>{apiProductsError}</span>
              <button
                type="button"
                onClick={() => void loadApiProducts()}
                className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full whitespace-nowrap text-left text-xs">
              <thead className="bg-slate-50/90 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="pl-4 pr-2.5 py-3">Product / Part Name</th>
                  <th className="px-2.5 py-3">Brand</th>
                  <th className="px-2.5 py-3">OEM / Part Number</th>
                  <th className="px-2.5 py-3">SKU</th>
                  <th className="px-2.5 py-3">Compatible Vehicle / Model / Year</th>
                  <th className="px-2.5 py-3">Rack / Bin</th>
                  <th className="px-2.5 py-3">Stock Availability</th>
                  <th className="pl-2.5 pr-4 py-3 text-right">Details / Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {apiProducts.map(p => {
                  const isEmpty = p.stock === 0;
                  const isLow = p.stock > 0 && p.stock <= p.minimum;
                  return (
                    <tr key={p.id} className="transition-colors hover:bg-slate-50/75">
                      <td className="pl-4 pr-2.5 py-3">
                        <div className="flex items-center gap-2.5">
                          <ProductMark category={p.category} />
                          <div className="min-w-0">
                            <p className="text-xs font-bold text-slate-900">{p.name}</p>
                            <p className="mt-0.5 text-[11px] text-slate-500">{p.category}</p>
                          </div>
                        </div>
                      </td>
                      <td className="px-2.5 py-3 font-medium text-slate-800">{p.brand}</td>
                      <td className="px-2.5 py-3 font-mono text-[11px] text-slate-700">{p.part || '—'}</td>
                      <td className="px-2.5 py-3 font-mono text-[11px] font-semibold text-slate-800">{p.sku}</td>
                      <td className="px-2.5 py-3">
                        <p className="font-semibold text-slate-900">{p.manufacturer}</p>
                        <p className="mt-0.5 text-[11px] text-slate-500">
                          {p.model} ({p.year}){p.variant ? ` · ${p.variant}` : ''}
                        </p>
                      </td>
                      <td className="px-2.5 py-3">
                        <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-slate-700">
                          {p.rack || 'N/A'}
                        </span>
                      </td>
                      <td className="px-2.5 py-3">
                        <div className="flex items-center gap-1.5">
                          <Badge tone={isEmpty ? 'red' : isLow ? 'amber' : 'green'}>
                            {isEmpty ? 'Out of Stock' : isLow ? 'Low Stock' : 'In Stock'}
                          </Badge>
                          <span className="font-mono text-[11px] text-slate-600 tabular-nums">{p.stock}u</span>
                        </div>
                      </td>
                      <td className="pl-2.5 pr-4 py-3 text-right">
                        <button
                          type="button"
                          className="rounded-md px-2 py-1 text-xs font-semibold text-blue-600 hover:bg-blue-50 hover:text-blue-800 transition cursor-pointer"
                          onClick={() => {
                            setDraft(p);
                            setModal('details');
                          }}
                        >
                          Details
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {apiProductsLoading && !apiProducts.length && (
              <div className="px-6 py-10 text-center text-xs text-slate-500" role="status">
                Loading compatible parts...
              </div>
            )}

            {!apiProductsLoading && !apiProductsError && !apiProducts.length && (
              <div className="px-6 py-12 text-center text-xs text-slate-500">
                <Icon name="car" className="mx-auto h-8 w-8 text-slate-300" />
                <p className="mt-2 font-semibold text-slate-700">No compatible spare parts match this vehicle selection</p>
                <p className="mt-0.5">Try selecting another manufacturer, clearing model/year filters, or resetting search.</p>
                {hasActiveCompatFilters && (
                  <button
                    type="button"
                    className={`${secondary} mt-4 min-h-8 rounded-lg px-3.5 text-xs`}
                    onClick={resetCompatFilters}
                  >
                    Reset Vehicle Filters
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 px-4 py-3 text-xs text-slate-500">
            <span>
              Showing <strong className="font-mono text-slate-700">{apiProducts.length}</strong> of{' '}
              <strong className="font-mono text-slate-700">{apiProductsPagination.total}</strong> catalogued fitment parts
            </span>
            <div className="flex items-center gap-2">
              {hasActiveCompatFilters && <span className="font-medium text-blue-600">Vehicle filters active</span>}
              {apiProductsPagination.pages > 1 && (
                <div className="inline-flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={apiProductsPage <= 1 || apiProductsLoading}
                    onClick={() => setApiProductsPage(p => Math.max(1, p - 1))}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                  >
                    Previous
                  </button>
                  <span className="font-mono text-[11px] text-slate-600">
                    Page {apiProductsPagination.page} of {apiProductsPagination.pages}
                  </span>
                  <button
                    type="button"
                    disabled={apiProductsPage >= apiProductsPagination.pages || apiProductsLoading}
                    onClick={() => setApiProductsPage(p => Math.min(apiProductsPagination.pages, p + 1))}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                  >
                    Next
                  </button>
                </div>
              )}
            </div>
          </div>
        </section>
      </div>
    );
  }

  function getActivityMeta(m: Movement) {
    const kind = classifyMovement(m);
    if (kind === 'sale') return { label: 'Sales', tone: 'blue' as const };
    if (kind === 'purchase') return { label: 'Purchases', tone: 'green' as const };
    if (kind === 'return') return { label: 'Returns', tone: 'amber' as const };
    if (kind === 'restock' || kind === 'adjustment_in' || kind === 'adjustment_out') {
      return { label: 'Inventory', tone: kind === 'adjustment_out' ? ('red' as const) : ('green' as const) };
    }
    return { label: 'System & Accounts', tone: 'slate' as const };
  }

  function renderActivityLogs() {
    if (!admin) {
      return (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-center text-sm font-semibold text-rose-700">
          Only Shop Owners and Admins can view activity logs.
        </div>
      );
    }

    const latestActivity = apiActivities[0] || null;
    const hasActiveFilters = Boolean(
      search.trim() ||
        activityEventTypeFilter ||
        activityEntityTypeFilter ||
        activityActorRoleFilter ||
        activityFromDate ||
        activityToDate
    );

    const resetActivityFilters = () => {
      setSearch('');
      setActivityEventTypeFilter('');
      setActivityEntityTypeFilter('');
      setActivityActorRoleFilter('');
      setActivityFromDate('');
      setActivityToDate('');
      setApiActivitiesPage(1);
    };

    const entityBadgeTone = (entityType: string): 'blue' | 'green' | 'amber' | 'red' | 'slate' => {
      const clean = entityType.toLowerCase();
      if (clean.includes('invoice') || clean.includes('sale')) return 'blue';
      if (clean.includes('purchase')) return 'green';
      if (clean.includes('return')) return 'amber';
      if (clean.includes('product') || clean.includes('inventory') || clean.includes('stock')) return 'slate';
      return 'slate';
    };

    return (
      <div className="space-y-4">
        {/* A. Activity Logs Header */}
        <section className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-2xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-bold tracking-tight text-slate-900">Activity Logs</h2>
                <Badge tone="slate">{apiActivitiesPagination.total.toLocaleString()} records</Badge>
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                Read-only server audit trail · Latest:{' '}
                <strong className="text-slate-700">
                  {latestActivity?.occurred_at
                    ? new Date(latestActivity.occurred_at).toLocaleString('en-IN', {
                        dateStyle: 'medium',
                        timeStyle: 'short',
                      })
                    : 'No activity loaded'}
                </strong>
              </p>
            </div>
          </div>
        </section>

        {/* B. Search, Filters & Activity Table */}
        <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
          <div className="flex flex-col gap-2.5 border-b border-slate-100 p-4 sm:flex-row sm:flex-wrap sm:items-center">
            <div className="relative min-w-0 flex-1 sm:min-w-56">
              <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                aria-label="Search activities"
                className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                placeholder="Search by summary, entity label, or event type..."
                value={search}
                onChange={e => setSearch(e.target.value)}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <select
                aria-label="Filter entity type"
                className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                value={activityEntityTypeFilter}
                onChange={e => setActivityEntityTypeFilter(e.target.value)}
              >
                <option value="">All entities</option>
                <option value="invoice">Invoice</option>
                <option value="invoice_return">Return</option>
                <option value="purchase">Purchase</option>
                <option value="product">Product</option>
                <option value="customer">Customer</option>
                <option value="supplier">Supplier</option>
                <option value="archive">Archive</option>
                <option value="shop">Shop</option>
                <option value="staff">Staff</option>
              </select>

              <select
                aria-label="Filter actor role"
                className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                value={activityActorRoleFilter}
                onChange={e => setActivityActorRoleFilter(e.target.value)}
              >
                <option value="">All roles</option>
                <option value="Shop Owner">Shop Owner</option>
                <option value="Admin">Admin</option>
                <option value="Billing Staff">Billing Staff</option>
                <option value="Viewer">Viewer</option>
              </select>

              <input
                type="text"
                aria-label="Filter event type"
                placeholder="Event type..."
                className={`${input} min-h-9 w-36 rounded-lg px-3 py-1.5 text-xs`}
                value={activityEventTypeFilter}
                onChange={e => setActivityEventTypeFilter(e.target.value)}
              />

              <input
                type="date"
                aria-label="Filter activity from date"
                className={`${input} min-h-9 w-auto rounded-lg px-2.5 py-1.5 text-xs`}
                value={activityFromDate}
                onChange={e => setActivityFromDate(e.target.value)}
              />
              <span className="text-xs text-slate-400">to</span>
              <input
                type="date"
                aria-label="Filter activity to date"
                className={`${input} min-h-9 w-auto rounded-lg px-2.5 py-1.5 text-xs`}
                value={activityToDate}
                onChange={e => setActivityToDate(e.target.value)}
              />

              {hasActiveFilters && (
                <button
                  type="button"
                  className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
                  onClick={resetActivityFilters}
                >
                  <Icon name="close" className="h-3.5 w-3.5" />
                  Reset
                </button>
              )}
            </div>
          </div>

          {apiActivitiesError && (
            <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
              <span>{apiActivitiesError}</span>
              <button
                type="button"
                onClick={() => void loadApiActivities()}
                className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          {apiActivitiesLoading && (
            <div role="status" className="px-4 py-3 text-xs font-medium text-slate-500">
              Loading activity logs...
            </div>
          )}

          <div className="overflow-x-auto">
            {apiActivities.length > 0 ? (
              <table className="w-full min-w-[780px] text-left text-xs sm:text-sm">
                <thead className="border-b border-slate-100 bg-slate-50/90 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Summary / Event</th>
                    <th className="px-4 py-3">Actor Role</th>
                    <th className="px-4 py-3">Related Entity</th>
                    <th className="px-4 py-3">Entity Type</th>
                    <th className="px-4 py-3">Occurred At</th>
                    <th className="px-4 py-3 text-right">Details</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {apiActivities.map(logItem => (
                    <tr key={logItem.id} className="transition-colors hover:bg-slate-50/70">
                      <td className="px-4 py-3.5 align-top">
                        <p className="font-semibold text-slate-900">{logItem.summary}</p>
                        <p className="mt-0.5 font-mono text-[11px] text-slate-500">{logItem.event_type}</p>
                      </td>
                      <td className="px-4 py-3.5 align-top text-xs font-medium text-slate-700">
                        {logItem.actor_role}
                        {logItem.actor_user_id !== null && (
                          <span className="ml-1 font-mono text-[11px] text-slate-400">#{logItem.actor_user_id}</span>
                        )}
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <p className="font-medium text-slate-800">{logItem.entity_label || '—'}</p>
                        {logItem.entity_id !== null && (
                          <p className="mt-0.5 font-mono text-[11px] text-slate-500">ID: {logItem.entity_id}</p>
                        )}
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap">
                        <Badge tone={entityBadgeTone(logItem.entity_type)}>{logItem.entity_type}</Badge>
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap font-mono text-xs text-slate-500">
                        {logItem.occurred_at
                          ? new Date(logItem.occurred_at).toLocaleString('en-IN', {
                              dateStyle: 'short',
                              timeStyle: 'short',
                            })
                          : '—'}
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                        <button
                          type="button"
                          className="inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50/60 hover:text-blue-700 cursor-pointer"
                          onClick={() => void openApiActivityDetail(logItem.id, logItem)}
                        >
                          Details
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : !apiActivitiesLoading && !apiActivitiesError ? (
              <div className="px-6 py-12 text-center text-xs text-slate-500">
                <p className="text-sm font-semibold text-slate-700">
                  {apiActivitiesPagination.total === 0 && !hasActiveFilters
                    ? 'No activity recorded yet'
                    : 'No activities match your current filters'}
                </p>
                <p className="mt-1">
                  {apiActivitiesPagination.total === 0 && !hasActiveFilters
                    ? 'Server audit events will appear here automatically.'
                    : 'Try clearing your search query, entity, role, event type, or date range.'}
                </p>
                {hasActiveFilters && (
                  <button
                    type="button"
                    className="mt-3 inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                    onClick={resetActivityFilters}
                  >
                    Reset Filters
                  </button>
                )}
              </div>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/50 px-4 py-2.5 text-[11px] text-slate-500">
            <span>
              Showing <strong className="font-mono text-slate-700">{apiActivities.length}</strong> of{' '}
              <strong className="font-mono text-slate-700">{apiActivitiesPagination.total}</strong> activities
            </span>
            {apiActivitiesPagination.pages > 1 && (
              <div className="inline-flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={apiActivitiesPage <= 1 || apiActivitiesLoading}
                  onClick={() => setApiActivitiesPage(p => Math.max(1, p - 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Previous
                </button>
                <span className="font-mono text-[11px] text-slate-600">
                  Page {apiActivitiesPagination.page} of {apiActivitiesPagination.pages}
                </span>
                <button
                  type="button"
                  disabled={apiActivitiesPage >= apiActivitiesPagination.pages || apiActivitiesLoading}
                  onClick={() => setApiActivitiesPage(p => Math.min(apiActivitiesPagination.pages, p + 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Next
                </button>
              </div>
            )}
          </div>
        </section>
      </div>
    );
  }

  function renderPOS() {
    const cartItemCount = cart.reduce((sumQty, item) => sumQty + item.qty, 0);

    return (
      <div className="space-y-5">
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_380px] xl:grid-cols-[minmax(0,1fr)_410px]">
          {/* LEFT: Compact Barcode Scanner + Catalogue */}
          <div className="min-w-0 space-y-4">
            {/* Compact POS Scanner Bar */}
            <section className="rounded-xl border border-blue-200/90 bg-white p-4 shadow-2xs">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-600 text-white">
                    <Icon name="scan" className="h-4 w-4" />
                  </span>
                  <div>
                    <h2 className="text-sm font-bold tracking-tight text-slate-900">Instant Barcode Scanner</h2>
                    <p className="text-[11px] text-slate-500">Scan barcode or enter SKU to add directly to cart</p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                    Scanner Active
                  </span>
                  <button
                    type="button"
                    className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition cursor-pointer"
                    onClick={() => document.getElementById('pos-test-lab')?.scrollIntoView({ behavior: 'smooth' })}
                  >
                    Test Lab ↓
                  </button>
                </div>
              </div>

              <form
                className="flex flex-wrap gap-2"
                onSubmit={e => {
                  e.preventDefault();
                  if (scan.trim()) handleScan();
                }}
              >
                <div className="relative min-w-48 flex-1">
                  <input
                    ref={scanRef}
                    className={`${input} min-h-10 rounded-lg pl-9 font-mono text-sm tracking-wide`}
                    aria-label="Product barcode"
                    placeholder="Scan barcode with handheld gun or press Enter..."
                    value={scan}
                    onChange={e => setScan(e.target.value)}
                  />
                  <Icon name="scan" className="absolute left-3 top-3 h-4 w-4 text-slate-400" />
                </div>
                <button className={`${primary} min-h-10 rounded-lg px-4 text-xs`} type="submit">
                  Lookup
                </button>
                <button
                  type="button"
                  className={`${secondary} min-h-10 rounded-lg px-3.5 text-xs`}
                  onClick={startCamera}
                  aria-label="Open camera barcode scanner"
                  title="Scan using camera"
                >
                  <Icon name="camera" className="h-4 w-4 text-slate-600" />
                  <span className="hidden sm:inline">Camera</span>
                </button>
              </form>
            </section>

            {/* Inline Unrecognized Barcode Message */}
            {unknown && (
              <div
                role="alert"
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50/90 px-4 py-3 text-xs text-amber-900"
              >
                <div className="flex items-center gap-2.5">
                  <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-amber-100 text-amber-700">
                    <Icon name="alert" className="h-4 w-4" />
                  </span>
                  <div>
                    <p className="font-bold text-slate-900">
                      Unrecognized Barcode: <span className="font-mono">{draft.barcode}</span>
                    </p>
                    <p className="text-amber-800">
                      No matching active spare part was found in the catalogue.
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  {admin && (
                    <button
                      type="button"
                      className="rounded-lg bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 transition cursor-pointer"
                      onClick={() => setModal('product')}
                    >
                      Register Part
                    </button>
                  )}
                  <button
                    type="button"
                    aria-label="Dismiss unrecognized barcode alert"
                    className="rounded-lg border border-amber-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-600 hover:bg-amber-100/50 transition cursor-pointer"
                    onClick={() => setUnknown(false)}
                  >
                    Dismiss
                  </button>
                </div>
              </div>
            )}

            {/* Product Search & Catalogue Grid */}
            <section className="rounded-xl border border-slate-200/90 bg-white shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
                <div>
                  <h2 className="text-sm font-bold tracking-tight text-slate-900">Select Spares from Catalogue</h2>
                  <p className="mt-0.5 text-[11px] text-slate-500">Click any available item to add to invoice</p>
                </div>
                <span className="rounded-md bg-slate-100 px-2.5 py-1 font-mono text-[11px] font-semibold text-slate-600">
                  {posProductsPagination.total} parts
                </span>
              </div>

              <div className="p-4">
                <div className="mb-3.5 flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
                  <div className="relative min-w-0 flex-1 sm:min-w-44">
                    <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                    <input
                      aria-label="Filter billing items"
                      className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                      placeholder="Filter by part name, brand, SKU or barcode..."
                      value={search}
                      onChange={e => setSearch(e.target.value)}
                    />
                  </div>
                  <select
                    aria-label="Filter POS category"
                    className={`${input} min-h-9 w-full rounded-lg px-2.5 py-1.5 text-xs sm:w-auto`}
                    value={category}
                    onChange={e => setCategory(e.target.value)}
                  >
                    {Array.from(
                      new Set([
                        'All categories',
                        ...catalogueOptions.categories,
                        ...posProducts.map(p => p.category).filter(Boolean),
                        ...(category !== 'All categories' ? [category] : []),
                      ])
                    ).map(c => (
                      <option key={c}>{c}</option>
                    ))}
                  </select>
                  <select
                    aria-label="Filter POS stock"
                    className={`${input} min-h-9 w-full rounded-lg px-2.5 py-1.5 text-xs sm:w-auto`}
                    value={stockFilter}
                    onChange={e => setStockFilter(e.target.value)}
                  >
                    {['All stock', 'In stock', 'Low stock', 'Out of stock'].map(s => (
                      <option key={s}>{s}</option>
                    ))}
                  </select>
                </div>

                {posProductsError && (
                  <div role="alert" className="mb-3.5 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                    <span>{posProductsError}</span>
                    <button
                      type="button"
                      onClick={() => void loadPosProducts(search, posProductsPage, category, stockFilter)}
                      className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                    >
                      Retry
                    </button>
                  </div>
                )}

                {posProductsLoading && !posProducts.length ? (
                  <div className="py-10 text-center text-xs text-slate-500" role="status">
                    Loading POS catalogue...
                  </div>
                ) : posProducts.length ? (
                  <div className="grid gap-2.5 sm:grid-cols-2 2xl:grid-cols-3">
                    {posProducts.map(p => (
                      <button
                        key={p.id}
                        type="button"
                        className="group flex flex-col justify-between gap-2.5 rounded-lg border border-slate-200/90 bg-white p-3 text-left transition-all hover:border-blue-500/50 hover:bg-blue-50/20 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:opacity-55 cursor-pointer"
                        onClick={() => addToCart(p)}
                        disabled={!p.stock || !p.active}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0 flex-1">
                            <p className="truncate text-xs font-bold text-slate-900 group-hover:text-blue-700">{p.name}</p>
                            <p className="truncate text-[11px] text-slate-500">{p.brand}</p>
                          </div>
                          <Badge tone={!p.stock ? 'red' : p.stock <= p.minimum ? 'amber' : 'green'}>
                            {p.stock > 0 ? `${p.stock} left` : 'Out'}
                          </Badge>
                        </div>

                        <div className="flex items-center justify-between gap-2 text-[11px] text-slate-500 font-mono">
                          <span className="truncate">{p.sku}</span>
                          <span className="shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600">
                            {p.rack || 'N/A'}
                          </span>
                        </div>

                        <div className="flex items-center justify-between border-t border-slate-100 pt-2">
                          <span className="font-mono text-sm font-bold text-blue-600 tabular-nums">{money(p.price)}</span>
                          <span className="inline-flex h-6 w-6 items-center justify-center rounded-md bg-blue-50 text-blue-600 group-hover:bg-blue-600 group-hover:text-white transition-colors">
                            <Icon name="plus" className="h-3.5 w-3.5" />
                          </span>
                        </div>
                      </button>
                    ))}
                  </div>
                ) : !posProductsError ? (
                  <div className="py-10 text-center text-xs text-slate-500">
                    <Icon name="search" className="mx-auto h-7 w-7 text-slate-300" />
                    <p className="mt-2 font-semibold text-slate-700">No matching spare parts</p>
                    <p className="mt-0.5">Try searching by a different name, brand, SKU, or barcode.</p>
                  </div>
                ) : null}

                {posProductsPagination.pages > 1 && (
                  <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3 text-xs text-slate-500">
                    <span>
                      Showing <strong className="font-mono text-slate-700">{posProducts.length}</strong> of{' '}
                      <strong className="font-mono text-slate-700">{posProductsPagination.total}</strong> parts
                    </span>
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={posProductsPage <= 1 || posProductsLoading}
                        onClick={() => setPosProductsPage(p => Math.max(1, p - 1))}
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                      >
                        Previous
                      </button>
                      <span className="font-mono text-[11px] text-slate-600">
                        Page {posProductsPagination.page} of {posProductsPagination.pages}
                      </span>
                      <button
                        type="button"
                        disabled={posProductsPage >= posProductsPagination.pages || posProductsLoading}
                        onClick={() => setPosProductsPage(p => Math.min(posProductsPagination.pages, p + 1))}
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                      >
                        Next
                      </button>
                    </div>
                  </div>
                )}
              </div>
            </section>
          </div>

          {/* RIGHT: Sticky Active Customer Invoice */}
          <section className="flex flex-col rounded-xl border border-slate-200/90 bg-white shadow-2xs lg:sticky lg:top-[72px] lg:max-h-[calc(100vh-5.25rem)]">
            <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-sm font-bold tracking-tight text-slate-900">Active Customer Invoice</h2>
                  <span className="rounded-md bg-blue-50 px-1.5 py-0.5 font-mono text-[10px] font-bold text-blue-700">
                    {cartItemCount} {cartItemCount === 1 ? 'item' : 'items'}
                  </span>
                </div>
                <p className="mt-0.5 font-mono text-[11px] text-slate-500">
                  Draft Invoice
                </p>
              </div>
              <button
                type="button"
                className="text-xs font-semibold text-rose-600 hover:underline disabled:opacity-40 cursor-pointer"
                disabled={!cart.length && discount === 0}
                onClick={() => {
                  setCart([]);
                  setDiscount(0);
                }}
              >
                Clear Cart
              </button>
            </div>

            <div className="flex min-h-0 flex-1 flex-col gap-3.5 overflow-y-auto p-4">
              {/* Customer Selection: Walk-in vs Registered */}
              <div className="space-y-2.5">
                <div className="grid grid-cols-2 gap-1.5" role="group" aria-label="Customer Type">
                  <button
                    type="button"
                    aria-pressed={posCustomerMode === 'walkin'}
                    className={`h-8 rounded-lg text-xs font-semibold transition cursor-pointer ${
                      posCustomerMode === 'walkin'
                        ? 'bg-blue-600 text-white shadow-2xs'
                        : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                    }`}
                    onClick={() => {
                      setPosCustomerMode('walkin');
                      setPosSelectedCustomerId('');
                      setPosSelectedCustomerCache(null);
                      setPosCustomersError(null);
                      setCustomer('Walk-in Customer');
                      setPhone('');
                    }}
                  >
                    Walk-in Customer
                  </button>
                  <button
                    type="button"
                    aria-pressed={posCustomerMode === 'registered'}
                    className={`h-8 rounded-lg text-xs font-semibold transition cursor-pointer ${
                      posCustomerMode === 'registered'
                        ? 'bg-blue-600 text-white shadow-2xs'
                        : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                    }`}
                    onClick={() => {
                      setPosCustomerMode('registered');
                    }}
                  >
                    Registered Customer
                  </button>
                </div>

                {posCustomerMode === 'walkin' ? (
                  <div className="grid gap-2.5 sm:grid-cols-2">
                    <Field label="Customer Name">
                      <input
                        className={`${input} min-h-9 rounded-lg px-3 py-1.5 text-xs`}
                        value={customer}
                        placeholder="Walk-in Customer"
                        onChange={e => setCustomer(e.target.value)}
                      />
                    </Field>

                    <Field label="Mobile Phone">
                      <input
                        className={`${input} min-h-9 rounded-lg px-3 py-1.5 text-xs font-mono`}
                        placeholder="+91 98765 43210"
                        value={phone}
                        onChange={e => setPhone(e.target.value)}
                      />
                    </Field>
                  </div>
                ) : (
                  <div className="space-y-2 rounded-lg border border-slate-200/80 bg-slate-50/60 p-2.5">
                    <input
                      aria-label="Search registered customer"
                      className={`${input} min-h-8 rounded-lg px-3 py-1 text-xs`}
                      placeholder="Search customer by name or phone..."
                      value={posCustomerQuery}
                      onChange={e => setPosCustomerQuery(e.target.value)}
                    />

                    {posCustomersError && (
                      <div role="alert" className="flex items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-2.5 py-1.5 text-[11px] font-medium text-red-700">
                        <span>{posCustomersError}</span>
                        <button
                          type="button"
                          onClick={() => void searchPosCustomers(posCustomerQuery, 1, false)}
                          className="rounded border border-red-200 bg-white px-2 py-0.5 text-[11px] font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                        >
                          Retry
                        </button>
                      </div>
                    )}

                    {posCustomersLoading && (
                      <p className="text-[11px] text-slate-500" role="status">
                        Searching customers...
                      </p>
                    )}

                    {!posCustomersLoading && !posCustomersError && posCustomers.length === 0 && (
                      <p className="text-[11px] font-medium text-slate-500">
                        {posCustomerQuery.trim() ? 'No matching registered customers.' : 'No registered customers found.'}
                      </p>
                    )}

                    {(() => {
                      const posCustomerOptions = mergeSelectedOption(posCustomers, [posSelectedCustomerCache]);
                      return (
                        <select
                          aria-label="Registered Customer"
                          className={`${input} min-h-9 rounded-lg px-3 py-1.5 text-xs`}
                          value={posSelectedCustomerId}
                          onChange={e => {
                            const nextId = e.target.value;
                            setPosSelectedCustomerId(nextId);
                            const chosen = posCustomerOptions.find(c => c.id === nextId) || null;
                            setPosSelectedCustomerCache(chosen);
                            if (chosen) {
                              setCustomer(chosen.name);
                              setPhone(chosen.phone);
                            }
                          }}
                        >
                          <option value="">Select a registered customer...</option>
                          {posCustomerOptions.map(c => (
                            <option key={c.id} value={c.id}>
                              {c.name} ({c.phone})
                            </option>
                          ))}
                        </select>
                      );
                    })()}

                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
                      <span>
                        {posSelectedCustomerCache ? (
                          <>
                            Selected: <strong className="text-slate-900">{posSelectedCustomerCache.name}</strong> ·{' '}
                            <span className="font-mono">{posSelectedCustomerCache.phone}</span> · Bal:{' '}
                            <strong className="font-mono">{money(posSelectedCustomerCache.balance)}</strong>
                          </>
                        ) : (
                          'No registered customer selected'
                        )}
                      </span>
                      {posCustomersPagination.page < posCustomersPagination.pages && (
                        <button
                          type="button"
                          disabled={posCustomersLoading}
                          onClick={() => void searchPosCustomers(posCustomerQuery, posCustomersPagination.page + 1, true)}
                          className="font-semibold text-blue-600 hover:underline disabled:opacity-50 cursor-pointer"
                        >
                          Load more customers
                        </button>
                      )}
                    </div>

                    {posSelectedCustomerCache && (() => {
                      const newTotals = computeCombinedInvoiceTotalsPaise(
                        cart.map(i => ({ unitPrice: i.product.price, quantity: i.qty })),
                        discount
                      );
                      const newTotalPaise = 'totalPaise' in newTotals ? newTotals.totalPaise : 0;
                      const pendingScopeKey =
                        authUser?.id && authShop?.id
                          ? getPaymentAttemptScopeKey(authUser.id, authShop.id, posSelectedCustomerCache.id)
                          : '';
                      const activePendingAttempt = pendingScopeKey
                        ? posPendingCombinedAttempts[pendingScopeKey] ?? null
                        : null;
                      const blockedRetry = activePendingAttempt
                        ? canRetryCombinedCheckoutAttempt(activePendingAttempt, null, {
                            userId: authUser?.id ?? '',
                            shopId: authShop?.id ?? '',
                            customerId: posSelectedCustomerCache.id,
                          })
                        : { allowed: true, reason: null };

                      return (
                        <PosCombinedSettlementPanel
                          customer={{
                            id: posSelectedCustomerCache.id,
                            name: posSelectedCustomerCache.name,
                            balance: posSelectedCustomerCache.balance,
                          }}
                          paymentMethod={method}
                          enabled={posCombinedEnabled}
                          autoMode={posCombinedAutoMode}
                          onToggleEnabled={next => {
                            setPosCombinedEnabled(next);
                            setPosCheckoutError(null);
                            if (next) {
                              setPosCombinedAutoMode(true);
                            }
                          }}
                          openInvoices={posOpenCustomerInvoices}
                          invoicesLoading={posOpenInvoicesLoading}
                          invoicesError={posOpenInvoicesError}
                          onRetryLoadInvoices={() =>
                            void loadPosCustomerOpenInvoices(Number(posSelectedCustomerCache.id))
                          }
                          selectedAllocations={posOldAllocations}
                          onChangeAllocation={(invId, val) => {
                            setPosCombinedAutoMode(false);
                            setPosOldAllocations(prev => ({ ...prev, [invId]: val }));
                            setPosCheckoutError(null);
                          }}
                          onToggleInvoiceSelection={(inv, checked) => {
                            setPosCombinedAutoMode(false);
                            setPosOldAllocations(prev => ({
                              ...prev,
                              [inv.id]: checked ? inv.balanceDue : '',
                            }));
                            setPosCheckoutError(null);
                          }}
                          onAutoAllocateFifo={() => {
                            setPosCombinedAutoMode(true);
                            const auto = computeAutoCombinedCheckoutAllocation(
                              posOpenCustomerInvoices,
                              newTotalPaise,
                              payment
                            );
                            setPosOldAllocations(auto.oldAllocationsMap);
                            setPosNewInvoiceAllocInput(auto.newInvoiceAllocatedAmount);
                            setPosCheckoutError(null);
                          }}
                          newInvoiceTotalPaise={newTotalPaise}
                          totalTenderedInput={payment}
                          newInvoiceAllocInput={posNewInvoiceAllocInput}
                          onChangeNewInvoiceAlloc={val => {
                            setPosCombinedAutoMode(false);
                            setPosNewInvoiceAllocInput(val);
                            setPosCheckoutError(null);
                          }}
                          pendingAttempt={activePendingAttempt}
                          pendingBlockedReason={blockedRetry.reason}
                          reconcileNotice={posCombinedReconcileNotice}
                          reconciling={posCombinedReconciling}
                          onReconcilePending={() => {
                            if (activePendingAttempt) {
                              void reconcilePosCombinedAttempt(activePendingAttempt);
                            }
                          }}
                          onRetryExactPending={() => {
                            if (activePendingAttempt) {
                              void executeCombinedCheckoutAttempt(activePendingAttempt);
                            }
                          }}
                          submitting={invoiceSubmitting}
                        />
                      );
                    })()}
                  </div>
                )}
              </div>

              {/* Cart Items List */}
              <div className="min-h-[120px] flex-1 overflow-y-auto divide-y divide-slate-100 rounded-lg border border-slate-200/80 bg-slate-50/40 px-3">
                {cart.length ? (
                  cart.map(i => (
                    <div className="py-2.5" key={i.product.id}>
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="truncate text-xs font-bold text-slate-900">{i.product.name}</p>
                          <p className="font-mono text-[11px] text-slate-500">
                            {money(i.product.price)} × {i.qty}
                          </p>
                        </div>
                        <button
                          type="button"
                          aria-label={`Remove ${i.product.name}`}
                          className="rounded p-0.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 transition cursor-pointer"
                          onClick={() => setCart(c => c.filter(x => x.product.id !== i.product.id))}
                        >
                          <Icon name="close" className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <div className="mt-2 flex items-center justify-between">
                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            aria-label="Decrease quantity"
                            className="flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white text-xs font-bold text-slate-700 hover:bg-slate-100 cursor-pointer"
                            onClick={() =>
                              setCart(c =>
                                c.map(x =>
                                  x.product.id === i.product.id ? { ...x, qty: Math.max(1, x.qty - 1) } : x
                                )
                              )
                            }
                          >
                            −
                          </button>
                          <span className="w-7 text-center font-mono text-xs font-bold text-slate-900 tabular-nums">
                            {i.qty}
                          </span>
                          <button
                            type="button"
                            aria-label="Increase quantity"
                            className="flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white text-xs font-bold text-slate-700 hover:bg-slate-100 cursor-pointer"
                            onClick={() => addToCart(i.product)}
                          >
                            +
                          </button>
                        </div>
                        <span className="font-mono text-xs font-bold text-slate-900 tabular-nums">
                          {money(i.product.price * i.qty)}
                        </span>
                      </div>
                    </div>
                  ))
                ) : (
                  <div className="flex h-full min-h-[120px] flex-col items-center justify-center py-6 text-center text-slate-400">
                    <Icon name="bag" className="h-7 w-7 text-slate-300" />
                    <p className="mt-1.5 text-xs font-semibold text-slate-600">Invoice cart is empty</p>
                    <p className="text-[11px]">Scan barcode or click a spare part on the left.</p>
                  </div>
                )}
              </div>

              {/* Financial Breakdown */}
              <div className="space-y-1.5 rounded-lg border border-slate-200/80 bg-slate-50/70 p-3 text-xs">
                <div className="flex justify-between text-slate-600">
                  <span>Subtotal</span>
                  <span className="font-mono font-medium text-slate-800 tabular-nums">{money(totals.subtotal)}</span>
                </div>
                <div className="flex items-center justify-between text-slate-600">
                  <label htmlFor="discount" className="font-medium">
                    Discount (%) {!admin && <span className="text-[10px] text-slate-400">max {configuredBillingDiscountLimit}%</span>}
                  </label>
                  <input
                    id="discount"
                    type="number"
                    min="0"
                    max={maxPosDiscount}
                    step="0.01"
                    className="h-7 w-18 rounded-md border border-slate-200 bg-white px-2 text-right font-mono text-xs outline-none focus:border-blue-500"
                    value={discount}
                    onChange={e =>
                      setDiscount(Math.min(maxPosDiscount, Math.max(0, Number(e.target.value))))
                    }
                  />
                </div>
                <div className="flex justify-between text-slate-600">
                  <span>GST (18%)</span>
                  <span className="font-mono font-medium text-slate-800 tabular-nums">{money(totals.tax)}</span>
                </div>
                <div className="flex items-center justify-between border-t border-slate-200 pt-2 text-sm font-extrabold text-slate-900">
                  <span>Grand Total</span>
                  <span className="font-mono text-base font-bold text-blue-600 tabular-nums">{money(totals.total)}</span>
                </div>
              </div>

              {/* Payment Mode & Settlement */}
              {(() => {
                const hasPendingForActiveCustomer =
                  posCustomerMode === 'registered' &&
                  Boolean(
                    authUser?.id &&
                      authShop?.id &&
                      posSelectedCustomerId.trim() &&
                      posPendingCombinedAttempts[
                        getPaymentAttemptScopeKey(authUser.id, authShop.id, posSelectedCustomerId.trim())
                      ]
                  );
                return (
                  <>
                    <div>
                      <p className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                        Payment Mode
                      </p>
                      <div className="grid grid-cols-4 gap-1.5" role="group" aria-label="Payment Mode">
                        {['Cash', 'UPI', 'Card', 'Credit'].map(m => (
                          <button
                            key={m}
                            type="button"
                            disabled={
                              invoiceSubmitting ||
                              (hasPendingForActiveCustomer && m === 'Credit') ||
                              hasPendingForActiveCustomer
                            }
                            aria-pressed={method === m}
                            className={`h-8 rounded-lg text-xs font-semibold transition-all cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 ${
                              method === m
                                ? 'bg-blue-600 text-white shadow-2xs'
                                : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                            }`}
                            onClick={() => setMethod(m)}
                          >
                            {m}
                          </button>
                        ))}
                      </div>
                    </div>

                    {method !== 'Credit' && (
                      <Field
                        label={
                          posCustomerMode === 'registered' && posCombinedEnabled
                            ? 'Received Today (Old Dues + New Purchase)'
                            : 'Amount Received (Leave empty for full settlement)'
                        }
                      >
                        <input
                          className={`${input} min-h-9 rounded-lg px-3 py-1.5 text-xs font-mono`}
                          type="number"
                          min="0"
                          max={posCustomerMode === 'registered' && posCombinedEnabled ? undefined : totals.total}
                          disabled={invoiceSubmitting || hasPendingForActiveCustomer}
                          placeholder={
                            posCustomerMode === 'registered' && posCombinedEnabled
                              ? 'Enter amount received today (e.g. 900.00)'
                              : `Exact: ${money(totals.total)}`
                          }
                          value={payment}
                          onChange={e => {
                            const nextVal = e.target.value;
                            setPayment(nextVal);
                            setPosCheckoutError(null);
                            if (
                              posCustomerMode === 'registered' &&
                              posCombinedEnabled &&
                              method !== 'Credit' &&
                              !hasPendingForActiveCustomer
                            ) {
                              const t = computeCombinedInvoiceTotalsPaise(
                                cart.map(i => ({ unitPrice: i.product.price, quantity: i.qty })),
                                discount
                              );
                              const newTotalPaise = 'error' in t ? 0 : t.totalPaise;
                              const nextState = computeNextPosCombinedState({
                                nextPayment: nextVal,
                                currentAutoMode: posCombinedAutoMode,
                                currentOldAllocations: posOldAllocations,
                                currentNewInvoiceAllocInput: posNewInvoiceAllocInput,
                                openInvoices: posOpenCustomerInvoices,
                                newInvoiceTotalPaise: newTotalPaise,
                                hasPendingAttempt: hasPendingForActiveCustomer,
                              });
                              setPosCombinedAutoMode(nextState.autoMode);
                              setPosOldAllocations(nextState.oldAllocations);
                              setPosNewInvoiceAllocInput(nextState.newInvoiceAllocInput);
                            }
                          }}
                        />
                      </Field>
                    )}
                  </>
                );
              })()}

              {posCheckoutError && (
                <div
                  role="alert"
                  className={`rounded-xl border px-3 py-2.5 text-xs font-medium ${
                    posAmbiguousFailure
                      ? 'border-amber-200 bg-amber-50 text-amber-900'
                      : 'border-red-200 bg-red-50 text-red-700'
                  }`}
                >
                  {posCheckoutError}
                </div>
              )}

              <button
                type="button"
                className={`${primary} min-h-10 w-full rounded-lg text-xs font-bold`}
                disabled={!cart.length || invoiceSubmitting}
                onClick={() => void completeInvoice()}
              >
                <Icon name="check" className="h-4 w-4" />
                {invoiceSubmitting ? 'Creating Invoice...' : 'Complete & Print Invoice'}
              </button>
            </div>
          </section>
        </div>

        {/* Barcode Test Lab placed cleanly below the primary billing workspace */}
        <div id="pos-test-lab">
          <BarcodeTestLab key="pos-test-lab" onSimulateScan={handleScan} activeContext="POS Billing" />
        </div>
      </div>
    );
  }

  function renderStock() {
    const liveFound = found;
    const isLowOrEmpty = liveFound ? liveFound.stock <= liveFound.minimum : false;

    return (
      <div className="space-y-5">
        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_360px] xl:grid-cols-[minmax(0,1fr)_390px]">
          {/* LEFT: Primary Scanner + Identified Part / Intake Form / Unknown Registration */}
          <div className="min-w-0 space-y-4">
            {/* Compact Stock Scanner Bar */}
            <section className="rounded-xl border border-blue-200/90 bg-white p-4 shadow-2xs">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-600 text-white">
                    <Icon name="scan" className="h-4 w-4" />
                  </span>
                  <div>
                    <h2 className="text-sm font-bold tracking-tight text-slate-900">Instant Barcode Scanner</h2>
                    <p className="text-[11px] text-slate-500">Scan physical barcode or enter SKU for inward restocking</p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                    Scanner Active
                  </span>
                  <button
                    type="button"
                    className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] font-semibold text-slate-600 hover:bg-slate-100 hover:text-slate-900 transition cursor-pointer"
                    onClick={() => document.getElementById('stock-test-lab')?.scrollIntoView({ behavior: 'smooth' })}
                  >
                    Test Lab ↓
                  </button>
                </div>
              </div>

              <form
                className="flex flex-wrap gap-2"
                onSubmit={e => {
                  e.preventDefault();
                  if (scan.trim()) handleScan();
                }}
              >
                <div className="relative min-w-48 flex-1">
                  <input
                    ref={scanRef}
                    className={`${input} min-h-10 rounded-lg pl-9 font-mono text-sm tracking-wide`}
                    aria-label="Product barcode"
                    placeholder="Scan barcode with handheld gun or press Enter..."
                    value={scan}
                    onChange={e => setScan(e.target.value)}
                  />
                  <Icon name="scan" className="absolute left-3 top-3 h-4 w-4 text-slate-400" />
                </div>
                <button className={`${primary} min-h-10 rounded-lg px-4 text-xs`} type="submit">
                  Lookup
                </button>
                <button
                  type="button"
                  className={`${secondary} min-h-10 rounded-lg px-3.5 text-xs`}
                  onClick={startCamera}
                  aria-label="Open camera barcode scanner"
                  title="Scan using camera"
                >
                  <Icon name="camera" className="h-4 w-4 text-slate-600" />
                  <span className="hidden sm:inline">Camera</span>
                </button>
              </form>
            </section>

            {/* Unrecognized Barcode Alert */}
            {unknown && (
              <div
                role="alert"
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50/90 px-4 py-3.5 text-xs text-amber-900 shadow-2xs"
              >
                <div className="flex items-center gap-3">
                  <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-amber-100 text-amber-700">
                    <Icon name="alert" className="h-4 w-4" />
                  </span>
                  <div>
                    <p className="font-bold text-slate-900">
                      Unrecognized Barcode: <span className="font-mono">{draft.barcode}</span>
                    </p>
                    <p className="mt-0.5 text-amber-800">
                      This spare part is not yet registered in the catalogue.
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  {admin && (
                    <button
                      type="button"
                      className={`${primary} min-h-9 rounded-lg px-3.5 text-xs`}
                      onClick={() => setModal('product')}
                    >
                      <Icon name="plus" className="h-3.5 w-3.5" />
                      Register New Part
                    </button>
                  )}
                  <button
                    type="button"
                    aria-label="Dismiss unrecognized barcode alert"
                    className="rounded-lg border border-amber-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-600 hover:bg-amber-100/50 transition cursor-pointer"
                    onClick={() => setUnknown(false)}
                  >
                    Dismiss
                  </button>
                </div>
              </div>
            )}

            {/* Identified Part & Stock Intake Form */}
            {liveFound && (
              <section className="rounded-xl border border-slate-200/90 bg-white shadow-2xs">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-5 py-3.5">
                  <div className="flex items-center gap-2">
                    <h2 className="text-sm font-bold tracking-tight text-slate-900">Part Identified</h2>
                    <Badge tone="green">Verified Barcode</Badge>
                  </div>
                  <div className="flex items-center gap-2">
                    {admin && (
                      <button
                        type="button"
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 transition cursor-pointer"
                        onClick={() => {
                          setAdjustError(null);
                          setAdjustReason('Manual Inventory Adjustment');
                          setFound(liveFound);
                          setQty(1);
                          setModal('adjust');
                        }}
                      >
                        Manual Adjustment
                      </button>
                    )}
                    <button
                      type="button"
                      aria-label="Clear selected part"
                      className="rounded-lg px-2 py-1 text-xs font-semibold text-slate-500 hover:bg-slate-100 hover:text-slate-700 transition cursor-pointer"
                      onClick={() => setFound(null)}
                    >
                      Clear
                    </button>
                  </div>
                </div>

                <div className="grid gap-5 p-5 lg:grid-cols-[minmax(0,1fr)_290px]">
                  <div className="space-y-4">
                    <div className="flex items-start gap-3">
                      <ProductMark category={liveFound.category} />
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <h3 className="text-base font-bold text-slate-900 leading-tight">{liveFound.name}</h3>
                          <Badge tone={!liveFound.stock ? 'red' : isLowOrEmpty ? 'amber' : 'green'}>
                            {liveFound.stock === 0 ? 'Out of stock' : isLowOrEmpty ? 'Low stock' : 'In stock'}
                          </Badge>
                        </div>
                        <p className="mt-1 text-xs text-slate-500">
                          {liveFound.brand} · {liveFound.category}
                        </p>
                      </div>
                    </div>

                    <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
                      <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3">
                        <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Current Stock</p>
                        <p className="mt-1 font-mono text-base font-bold text-slate-900 tabular-nums">
                          {liveFound.stock} units
                        </p>
                      </div>
                      <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3">
                        <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Minimum Stock</p>
                        <p className="mt-1 font-mono text-base font-bold text-slate-900 tabular-nums">
                          {liveFound.minimum} units
                        </p>
                      </div>
                      <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3 col-span-2 sm:col-span-1">
                        <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Rack Bin</p>
                        <p className="mt-1 font-mono text-base font-bold text-slate-900">
                          {liveFound.rack || 'N/A'}
                        </p>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 rounded-lg border border-slate-100 bg-slate-50/50 px-3.5 py-2.5 text-xs text-slate-600">
                      <span>
                        SKU: <strong className="font-mono text-slate-900">{liveFound.sku}</strong>
                      </span>
                      <span>
                        Barcode: <strong className="font-mono text-slate-900">{liveFound.barcode}</strong>
                      </span>
                    </div>
                  </div>

                  <form
                    className="flex flex-col justify-between space-y-3.5 rounded-xl border border-slate-200/90 bg-slate-50/70 p-4"
                    onSubmit={e => {
                      e.preventDefault();
                      void adjustStock(qty, 'Barcode Inward Restock');
                    }}
                  >
                    <div className="space-y-3">
                      {adjustError && (
                        <div role="alert" className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[11px] font-medium text-red-700">
                          {adjustError}
                        </div>
                      )}
                      <Field label="Quantity to Add / Restock">
                        <input
                          className={`${input} min-h-9 rounded-lg font-mono text-sm font-bold`}
                          type="number"
                          min="1"
                          step="1"
                          required
                          disabled={adjustSubmitting}
                          value={qty}
                          onChange={e => setQty(Number(e.target.value))}
                        />
                      </Field>

                      <div className="grid grid-cols-3 gap-1.5">
                        {[1, 5, 10].map(preset => (
                          <button
                            key={preset}
                            type="button"
                            disabled={adjustSubmitting}
                            className={`h-7 rounded-md border font-mono text-[11px] font-semibold transition cursor-pointer ${
                              qty === preset
                                ? 'border-blue-500 bg-blue-50 text-blue-700'
                                : 'border-slate-200 bg-white text-slate-700 hover:bg-blue-50 hover:text-blue-700 hover:border-blue-200'
                            }`}
                            onClick={() => setQty(preset)}
                          >
                            +{preset}
                          </button>
                        ))}
                      </div>

                      <div className="flex items-center justify-between rounded-lg border border-slate-200/90 bg-white px-3 py-2 text-xs">
                        <span className="text-slate-500">Updated Stock</span>
                        <strong className="font-mono text-sm font-bold text-emerald-700 tabular-nums">
                          {liveFound.stock + (Number.isFinite(qty) ? qty : 0)} units
                        </strong>
                      </div>
                    </div>

                    <button className={`${primary} min-h-10 w-full rounded-lg text-xs font-bold`} type="submit" disabled={adjustSubmitting}>
                      <Icon name="plus" className="h-4 w-4" />
                      {adjustSubmitting ? 'Updating...' : 'Confirm Receipt'}
                    </button>
                  </form>
                </div>
              </section>
            )}

            {/* Clean Empty State */}
            {!liveFound && !unknown && (
              <section className="rounded-xl border border-slate-200/90 bg-white px-6 py-10 text-center shadow-2xs">
                <span className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-blue-50 text-blue-600 ring-1 ring-blue-100">
                  <Icon name="scan" className="h-6 w-6" />
                </span>
                <h3 className="mt-3 text-sm font-bold text-slate-900">Ready for Barcode Scanning</h3>
                <p className="mt-1 text-xs text-slate-500">
                  Scan a spare part barcode or enter its SKU above to verify details and record incoming stock.
                </p>
              </section>
            )}
          </div>

          {/* RIGHT: Compact Recent Stock Activity Preview */}
          <section className="flex flex-col rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3.5">
              <div>
                <h2 className="text-sm font-bold tracking-tight text-slate-900">Recent Stock Activity</h2>
                <p className="mt-0.5 text-[11px] text-slate-500">Latest inward receipts &amp; adjustments</p>
              </div>
              <button
                type="button"
                className="inline-flex items-center gap-0.5 text-xs font-semibold text-blue-600 hover:text-blue-800 hover:underline cursor-pointer"
                onClick={() => navigate('Activity Logs')}
              >
                Activity Logs <Icon name="chevron" className="h-3.5 w-3.5" />
              </button>
            </div>

            {apiMovementsError && (
              <div role="alert" className="m-3 flex items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-[11px] font-medium text-red-700">
                <span>{apiMovementsError}</span>
                <button
                  type="button"
                  onClick={() => void loadApiMovements()}
                  className="rounded border border-red-200 bg-white px-2 py-0.5 text-[11px] font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                >
                  Retry
                </button>
              </div>
            )}

            {apiMovementsLoading && !apiMovements.length ? (
              <div className="p-8 text-center text-xs text-slate-500" role="status">
                Loading stock movements...
              </div>
            ) : apiMovements.length ? (
              <div className="divide-y divide-slate-100">
                {apiMovements.slice(0, 6).map(m => (
                  <div key={m.id} className="flex items-start justify-between gap-3 px-4 py-3 text-xs">
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-semibold text-slate-900">{m.product}</p>
                      <p className="mt-0.5 truncate text-[11px] text-slate-500">
                        {m.reason} · <span className="font-mono">{m.movementCode}</span>
                      </p>
                      <p className="mt-0.5 font-mono text-[10px] text-slate-400">
                        {m.date ? new Date(m.date).toLocaleString('en-IN', { dateStyle: 'short', timeStyle: 'short' }) : '—'} · {m.actorRole}
                      </p>
                    </div>
                    <span
                      className={`shrink-0 rounded-md px-2 py-0.5 font-mono text-xs font-bold tabular-nums ${
                        m.quantity >= 0 ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
                      }`}
                    >
                      {m.quantity > 0 ? `+${m.quantity}` : m.quantity}
                    </span>
                  </div>
                ))}
              </div>
            ) : !apiMovementsError ? (
              <div className="p-8 text-center text-xs text-slate-500">
                No stock movements logged yet.
              </div>
            ) : null}
          </section>
        </div>

        {/* Barcode Test Lab placed cleanly below the main stock-intake workspace */}
        <div id="stock-test-lab">
          <BarcodeTestLab key="stock-test-lab" onSimulateScan={handleScan} activeContext="Barcode Stock Inward" />
        </div>
      </div>
    );
  }

  function renderSuppliers() {
    const suppliers = apiSuppliers;
    const totalOutstanding = suppliers.reduce((acc, s) => acc + s.balance, 0);
    const suppliersWithDue = suppliers.filter(s => s.balance > 0).length;
    const query = search.trim();

    return (
      <div className="space-y-4">
        {/* A. Summary Cards */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Total Suppliers</p>
            <p className="mt-1 font-mono text-xl font-bold text-slate-900 tabular-nums">
              {apiSuppliersPagination.total.toLocaleString()}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              {suppliersWithDue} {suppliersWithDue === 1 ? 'vendor' : 'vendors'} with payable balance on this page
            </p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Page Payable Balance</p>
            <p
              className={`mt-1 font-mono text-xl font-bold tabular-nums ${
                totalOutstanding > 0 ? 'text-rose-600' : 'text-slate-900'
              }`}
            >
              {money(totalOutstanding)}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">Read-only payable across displayed suppliers</p>
          </div>
        </div>

        {/* B. Supplier Directory */}
        <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
          <div className="flex flex-col gap-2.5 border-b border-slate-100 p-4 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
            <div className="relative min-w-0 flex-1 sm:max-w-md">
              <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                aria-label="Search suppliers"
                className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                placeholder="Search by supplier name, phone, email or GSTIN..."
                value={search}
                onChange={e => setSearch(e.target.value)}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <label className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-slate-200 bg-slate-50/70 px-3 text-xs font-medium text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  aria-label="Include inactive suppliers"
                  checked={apiSuppliersIncludeInactive}
                  onChange={e => setApiSuppliersIncludeInactive(e.target.checked)}
                />
                Include inactive
              </label>
              {(query || apiSuppliersIncludeInactive) && (
                <button
                  type="button"
                  className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
                  onClick={() => {
                    setSearch('');
                    setApiSuppliersIncludeInactive(false);
                  }}
                >
                  <Icon name="close" className="h-3.5 w-3.5" />
                  Reset
                </button>
              )}
            </div>
          </div>

          {apiSuppliersError && (
            <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
              <span>{apiSuppliersError}</span>
              <button
                type="button"
                onClick={() => void loadApiSuppliers()}
                className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full min-w-[680px] text-left text-xs sm:text-sm">
              <thead className="border-b border-slate-100 bg-slate-50/90 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-3">Supplier Name</th>
                  <th className="px-4 py-3">Phone / Email</th>
                  <th className="px-4 py-3">GSTIN</th>
                  <th className="px-4 py-3 text-right">Outstanding Balance</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {suppliers.map(c => {
                  return (
                    <tr key={c.id} className="transition-colors hover:bg-slate-50/70">
                      <td className="px-4 py-3.5 align-top">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="font-semibold text-slate-900">{c.name}</p>
                          {!c.isActive && <Badge tone="red">Inactive</Badge>}
                        </div>
                        <p className="mt-0.5 text-xs text-slate-500">{c.address || 'Address not listed'}</p>
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <p className="font-mono text-xs font-medium text-slate-800">{c.phone}</p>
                        <p className="mt-0.5 text-xs text-slate-500">{c.email || '—'}</p>
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap">
                        {c.gst ? (
                          <Badge tone="slate">{c.gst}</Badge>
                        ) : (
                          <span className="text-xs text-slate-400">Unregistered</span>
                        )}
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                        <strong
                          className={`font-mono text-sm tabular-nums ${
                            c.balance > 0 ? 'text-rose-600' : 'text-slate-700'
                          }`}
                        >
                          {money(c.balance)}
                        </strong>
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                        <div className="inline-flex items-center justify-end gap-1.5">
                          <button
                            type="button"
                            className="inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50/60 hover:text-blue-700 cursor-pointer"
                            onClick={() => {
                              setContactFormError(null);
                              setContact({ ...c });
                              setModal('supplier_details');
                              void loadSupplierPurchaseHistory(Number(c.id));
                            }}
                          >
                            Details
                          </button>
                          {admin && (
                            <button
                              type="button"
                              className="inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 hover:text-slate-900 cursor-pointer"
                              onClick={() => {
                                setContactFormError(null);
                                setContact({ ...c });
                                setModal('contact');
                              }}
                            >
                              Edit
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {apiSuppliersLoading && (
              <div className="px-6 py-8 text-center text-xs text-slate-500">Loading suppliers...</div>
            )}

            {!apiSuppliersLoading && !suppliers.length && !apiSuppliersError && (
              <div className="px-6 py-12 text-center">
                <p className="text-sm font-semibold text-slate-700">
                  {!query ? 'No suppliers registered yet' : 'No suppliers match your search'}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  {!query
                    ? 'Registered suppliers will appear here. Use New Supplier above to register your first vendor.'
                    : 'Try clearing your search query to view all registered suppliers.'}
                </p>
                {query && (
                  <button
                    type="button"
                    className="mt-3 inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                    onClick={() => setSearch('')}
                  >
                    Reset Search
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/50 px-4 py-2.5 text-[11px] text-slate-500">
            <span>
              Showing <strong className="font-mono text-slate-700">{suppliers.length}</strong> of{' '}
              <strong className="font-mono text-slate-700">{apiSuppliersPagination.total}</strong> suppliers
            </span>
            {apiSuppliersPagination.pages > 1 && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={apiSuppliersPage <= 1 || apiSuppliersLoading}
                  onClick={() => setApiSuppliersPage(p => Math.max(1, p - 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Previous
                </button>
                <span className="font-mono text-[11px] text-slate-600">
                  Page {apiSuppliersPagination.page} of {apiSuppliersPagination.pages}
                </span>
                <button
                  type="button"
                  disabled={apiSuppliersPage >= apiSuppliersPagination.pages || apiSuppliersLoading}
                  onClick={() => setApiSuppliersPage(p => Math.min(apiSuppliersPagination.pages, p + 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Next
                </button>
              </div>
            )}
          </div>
        </section>
      </div>
    );
  }

  function renderCustomers() {
    const customers = apiCustomers;
    const customersWithDue = customers.filter(c => c.balance > 0);
    const settledCustomersCount = customers.length - customersWithDue.length;
    const totalOutstanding = customers.reduce((acc, c) => acc + c.balance, 0);
    const query = search.trim();

    return (
      <div className="space-y-4">
        {/* A. Summary Cards */}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Total Customers</p>
            <p className="mt-1 font-mono text-xl font-bold text-slate-900 tabular-nums">
              {apiCustomersPagination.total.toLocaleString()}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">Registered customer accounts</p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Customers with Balance
            </p>
            <p
              className={`mt-1 font-mono text-xl font-bold tabular-nums ${
                customersWithDue.length ? 'text-amber-600' : 'text-slate-900'
              }`}
            >
              {customersWithDue.length.toLocaleString()}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              {customersWithDue.length === 1 ? 'Account' : 'Accounts'} with pending dues on page
            </p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
              Page Outstanding Balance
            </p>
            <p
              className={`mt-1 font-mono text-xl font-bold tabular-nums ${
                totalOutstanding > 0 ? 'text-rose-600' : 'text-slate-900'
              }`}
            >
              {money(totalOutstanding)}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">Read-only receivable balance</p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Settled Accounts</p>
            <p className="mt-1 font-mono text-xl font-bold text-emerald-700 tabular-nums">
              {settledCustomersCount.toLocaleString()}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              {customers.length} {customers.length === 1 ? 'account' : 'accounts'} on current page
            </p>
          </div>
        </div>

        {/* B. Customer Directory */}
        <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
          <div className="flex flex-col gap-2.5 border-b border-slate-100 p-4 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
            <div className="relative min-w-0 flex-1 sm:max-w-md">
              <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                aria-label="Search customers"
                className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                placeholder="Search by customer name, phone, email or GSTIN..."
                value={search}
                onChange={e => setSearch(e.target.value)}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <label className="inline-flex min-h-9 items-center gap-2 rounded-lg border border-slate-200 bg-slate-50/70 px-3 text-xs font-medium text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  aria-label="Include inactive customers"
                  checked={apiCustomersIncludeInactive}
                  onChange={e => setApiCustomersIncludeInactive(e.target.checked)}
                />
                Include inactive
              </label>
              {(query || apiCustomersIncludeInactive) && (
                <button
                  type="button"
                  className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
                  onClick={() => {
                    setSearch('');
                    setApiCustomersIncludeInactive(false);
                  }}
                >
                  <Icon name="close" className="h-3.5 w-3.5" />
                  Reset
                </button>
              )}
            </div>
          </div>

          {apiCustomersError && (
            <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
              <span>{apiCustomersError}</span>
              <button
                type="button"
                onClick={() => void loadApiCustomers()}
                className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full min-w-[740px] text-left text-xs sm:text-sm">
              <thead className="border-b border-slate-100 bg-slate-50/90 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-3">Customer Name</th>
                  <th className="px-4 py-3">Phone / Email</th>
                  <th className="px-4 py-3">GSTIN / Type</th>
                  <th className="px-4 py-3">Account Status</th>
                  <th className="px-4 py-3 text-right">Outstanding Balance</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {customers.map(c => {
                  return (
                    <tr key={c.id} className="transition-colors hover:bg-slate-50/70">
                      <td className="px-4 py-3.5 align-top">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <p className="font-semibold text-slate-900">{c.name}</p>
                          {!c.isActive && <Badge tone="red">Inactive</Badge>}
                        </div>
                        <p className="mt-0.5 text-xs text-slate-500">{c.address || 'Address not listed'}</p>
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <p className="font-mono text-xs font-medium text-slate-800">{c.phone}</p>
                        <p className="mt-0.5 text-xs text-slate-500">{c.email || '—'}</p>
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap">
                        {c.gst ? (
                          <Badge tone="slate">{c.gst}</Badge>
                        ) : (
                          <Badge tone="amber">Retail Account</Badge>
                        )}
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap">
                        <Badge tone={c.isActive ? 'green' : 'red'}>
                          {c.isActive ? 'Active' : 'Inactive'}
                        </Badge>
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                        <strong
                          className={`font-mono text-sm tabular-nums ${
                            c.balance > 0 ? 'text-rose-600' : 'text-slate-700'
                          }`}
                        >
                          {money(c.balance)}
                        </strong>
                        <p className="mt-0.5 text-[11px]">
                          {c.balance > 0 ? (
                            <span className="font-medium text-rose-600">Due</span>
                          ) : (
                            <span className="text-emerald-700">Settled</span>
                          )}
                        </p>
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                        <div className="inline-flex items-center justify-end gap-1.5">
                          {(admin || canBill) &&
                            (c.balance > 0 ||
                              Boolean(
                                authUser?.id &&
                                  authShop?.id &&
                                  ambiguousPaymentAttempts[
                                    getPaymentAttemptScopeKey(authUser.id, authShop.id, c.id)
                                  ]
                              )) && (
                              <button
                                type="button"
                                className="inline-flex min-h-8 items-center rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 text-xs font-semibold text-emerald-700 transition hover:bg-emerald-100 cursor-pointer"
                                onClick={() => openRecordPaymentForCustomer(c)}
                              >
                                {authUser?.id &&
                                authShop?.id &&
                                ambiguousPaymentAttempts[
                                  getPaymentAttemptScopeKey(authUser.id, authShop.id, c.id)
                                ]
                                  ? 'Reconcile Payment'
                                  : 'Record Payment'}
                              </button>
                            )}
                          <button
                            type="button"
                            className="inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50/60 hover:text-blue-700 cursor-pointer"
                            onClick={() => {
                              setContactFormError(null);
                              setContact({ ...c });
                              setModal('ledger');
                              void loadCustomerLedgerInvoices(Number(c.id));
                              if (admin || canBill) {
                                void loadCustomerPayments(Number(c.id), 1);
                              }
                            }}
                          >
                            Ledger
                          </button>
                          {(admin || canBill) && (
                            <button
                              type="button"
                              className="inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 hover:text-slate-900 cursor-pointer"
                              onClick={() => {
                                setContactFormError(null);
                                setContact({ ...c });
                                setModal('contact');
                              }}
                            >
                              Edit
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {apiCustomersLoading && (
              <div className="px-6 py-8 text-center text-xs text-slate-500">Loading customers...</div>
            )}

            {!apiCustomersLoading && !customers.length && !apiCustomersError && (
              <div className="px-6 py-12 text-center">
                <p className="text-sm font-semibold text-slate-700">
                  {!query ? 'No customers registered yet' : 'No customers match your search'}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  {!query
                    ? 'Registered customers will appear here. Use New Customer above to register your first customer account.'
                    : 'Try clearing your search query to view all registered customers.'}
                </p>
                {query && (
                  <button
                    type="button"
                    className="mt-3 inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                    onClick={() => setSearch('')}
                  >
                    Reset Search
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/50 px-4 py-2.5 text-[11px] text-slate-500">
            <span>
              Showing <strong className="font-mono text-slate-700">{customers.length}</strong> of{' '}
              <strong className="font-mono text-slate-700">{apiCustomersPagination.total}</strong> customers
            </span>
            {apiCustomersPagination.pages > 1 && (
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={apiCustomersPage <= 1 || apiCustomersLoading}
                  onClick={() => setApiCustomersPage(p => Math.max(1, p - 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Previous
                </button>
                <span className="font-mono text-[11px] text-slate-600">
                  Page {apiCustomersPagination.page} of {apiCustomersPagination.pages}
                </span>
                <button
                  type="button"
                  disabled={apiCustomersPage >= apiCustomersPagination.pages || apiCustomersLoading}
                  onClick={() => setApiCustomersPage(p => Math.min(apiCustomersPagination.pages, p + 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Next
                </button>
              </div>
            )}
          </div>
        </section>
      </div>
    );
  }

  function renderReports() {
    if (role !== 'Admin / Owner' && role !== 'Viewer') {
      return (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-center text-sm font-semibold text-rose-700">
          You do not have permission to view reports.
        </div>
      );
    }

    const reportSections = [
      'Sales overview',
      'Purchase reports',
      'Stock valuation',
      'Estimated gross profit',
      'Six-month report',
      'Archived periods',
      'CSV Exports',
    ];

    const isDefaultPeriod =
      reportDatePreset === 'scope' && reportScope === 'six_month' && sixMonthKey === getCurrentSixMonthKey();

    const resetReportFilters = () => {
      setReportDatePreset('scope');
      setReportScope('six_month');
      setSixMonthKey(getCurrentSixMonthKey());
      setReportDate(toLocalDateInput());
      setReportMonth(toLocalMonthInput());
      setApiReportPage(1);
    };

    const applyPreset = (
      preset: 'scope' | 'today' | 'yesterday' | 'this_week' | 'this_month' | 'last_month' | 'this_year' | 'custom'
    ) => {
      const now = new Date();
      setReportDatePreset(preset);
      if (preset === 'scope') {
        setReportScope('six_month');
      } else if (preset === 'today') {
        setReportScope('daily');
        setReportDate(toLocalDateInput(now));
      } else if (preset === 'yesterday') {
        const y = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1);
        setReportScope('daily');
        setReportDate(toLocalDateInput(y));
      } else if (preset === 'this_month') {
        setReportScope('monthly');
        setReportMonth(toLocalMonthInput(now));
      } else if (preset === 'last_month') {
        const lm = new Date(now.getFullYear(), now.getMonth() - 1, 1);
        setReportScope('monthly');
        setReportMonth(toLocalMonthInput(lm));
      }
    };

    const allCsvExports: Array<{
      type: ReportExportType;
      title: string;
      desc: string;
      restrictedForViewer?: boolean;
    }> = [
      { type: 'stock_valuation', title: 'Stock Valuation', desc: 'Active SKU closing stock and cost valuation' },
      { type: 'low_stock', title: 'Low Stock Products', desc: 'Items at or below minimum stock threshold' },
      { type: 'customer_outstanding', title: 'Customer Outstanding', desc: 'Customer balances due (Owner/Admin)', restrictedForViewer: true },
      { type: 'supplier_outstanding', title: 'Supplier Outstanding', desc: 'Supplier balances payable (Owner/Admin)', restrictedForViewer: true },
      { type: 'purchases', title: 'Purchases Report', desc: 'Supplier purchase orders in selected period' },
      { type: 'product_sales', title: 'Product Sales', desc: 'Net quantities sold and revenue per product' },
      { type: 'reconciliation', title: 'Stock Reconciliation', desc: 'Opening, incoming, outgoing, and closing stock' },
      { type: 'payment_methods', title: 'Payment Methods', desc: 'Net sales breakdown by Cash, UPI, Card, Credit' },
      { type: 'gross_profit', title: 'Gross Profit Summary', desc: 'Net sales ex-tax, known COGS, and gross profit' },
      { type: 'archived_periods', title: 'Archived Periods', desc: 'Recorded six-month archive snapshots' },
      { type: 'active_sales', title: 'Active Sales Invoices', desc: 'Active invoice register with customer details (Owner/Admin)', restrictedForViewer: true },
    ];

    const quickExportTypeMap: Record<string, ReportExportType> = {
      'Sales overview': 'product_sales',
      'Purchase reports': 'purchases',
      'Stock valuation': 'stock_valuation',
      'Estimated gross profit': 'gross_profit',
      'Six-month report': 'reconciliation',
      'CSV Exports': 'reconciliation',
    };
    const quickExportType = quickExportTypeMap[report] || 'reconciliation';

    const totals = apiPeriodReport?.totals;
    const counts = apiPeriodReport?.counts;
    const productsList = apiPeriodReport?.reconciliation.items ?? [];
    const paymentMethods = apiPeriodReport?.payment_methods;
    const periodMeta = apiPeriodReport?.period;
    const existingArchive = apiPeriodReport?.existing_archive;
    const pagination = apiPeriodReport?.reconciliation.pagination;

    const netSales = Number(totals?.net_sales ?? 0);
    const grossSales = Number(totals?.gross_sales ?? 0);
    const returnsTotal = Number(totals?.returns_total ?? 0);
    const totalDiscount = Number(totals?.total_discount ?? 0);
    const totalTax = Number(totals?.total_tax ?? 0);
    const purchaseTotal = Number(totals?.purchase_total ?? 0);
    const netSalesExclTax = Number(totals?.net_sales_excl_tax ?? 0);
    const knownCogs = Number(totals?.known_cogs ?? 0);
    const knownGrossProfit = Number(totals?.known_gross_profit ?? 0);
    const unknownCostItemsCount = totals?.unknown_cost_items_count ?? 0;
    const isGpComplete = totals?.is_complete ?? true;
    const closingValuation = Number(totals?.closing_valuation ?? 0);
    const closingUnits = totals?.closing_units ?? 0;

    return (
      <div className="space-y-4">
        {admin && apiPendingArchives.length > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-200 bg-amber-50/80 px-4 py-3 text-xs text-amber-900">
            <div>
              <p className="font-bold text-slate-900">
                Completed Six-Month Period Ready for Archiving: {apiPendingArchives.map(p => p.label).join(', ')}
              </p>
              <p className="mt-0.5 text-amber-800">
                Review totals and confirm archiving without deleting any underlying historical records.
              </p>
            </div>
            <button
              type="button"
              className={primary}
              onClick={() => void openApiArchiveCreateModal(apiPendingArchives[0].key)}
            >
              Review &amp; Archive
            </button>
          </div>
        )}

        {/* A. Reports & Analytics Header + Period Controls */}
        <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
          <div className="flex flex-col gap-3 border-b border-slate-100 p-4 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-base font-bold tracking-tight text-slate-900">Reports &amp; Analytics</h2>
                {periodMeta && (
                  <Badge tone={periodMeta.is_completed ? (existingArchive ? 'green' : 'amber') : 'blue'}>
                    {periodMeta.is_completed ? (existingArchive ? 'Completed · Archived' : 'Completed') : 'In Progress'}
                  </Badge>
                )}
              </div>
              <p className="mt-0.5 text-xs text-slate-500">
                {periodMeta
                  ? `${periodMeta.label} (${dateLabel(periodMeta.start_date)} – ${dateLabel(periodMeta.end_date)})`
                  : 'Loading reporting period...'}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={apiExportingType !== null}
                className={secondary}
                onClick={() => void handleReportCsvExport(quickExportType)}
              >
                <Icon name="download" className="h-4 w-4" />
                {apiExportingType === quickExportType ? 'Exporting...' : 'CSV Export'}
              </button>
            </div>
          </div>

          {/* Date Presets & Pickers */}
          <div className="flex flex-col gap-3 bg-slate-50/60 px-4 py-3 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
            <div className="flex flex-wrap items-center gap-1.5">
              {(
                [
                  ['daily', 'Daily'],
                  ['monthly', 'Monthly'],
                  ['six_month', 'Six-Month'],
                ] as const
              ).map(([scopeKey, label]) => {
                const isActive = reportDatePreset === 'scope' && reportScope === scopeKey;
                return (
                  <button
                    key={scopeKey}
                    type="button"
                    aria-pressed={isActive}
                    onClick={() => {
                      setReportDatePreset('scope');
                      setReportScope(scopeKey);
                    }}
                    className={`min-h-8 rounded-lg px-2.5 text-xs font-semibold transition cursor-pointer ${
                      isActive
                        ? 'bg-blue-600 text-white shadow-2xs'
                        : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
              <span className="mx-0.5 hidden h-4 w-px bg-slate-200 sm:inline-block" />
              {(
                [
                  ['today', 'Today'],
                  ['yesterday', 'Yesterday'],
                  ['this_week', 'This Week'],
                  ['this_month', 'This Month'],
                  ['last_month', 'Last Month'],
                  ['this_year', 'This Year'],
                  ['custom', 'Custom Range'],
                ] as const
              ).map(([presetKey, label]) => {
                const isActive = reportDatePreset === presetKey;
                return (
                  <button
                    key={presetKey}
                    type="button"
                    aria-pressed={isActive}
                    onClick={() => applyPreset(presetKey)}
                    className={`min-h-8 rounded-lg px-2.5 text-xs font-semibold transition cursor-pointer ${
                      isActive
                        ? 'bg-blue-600 text-white shadow-2xs'
                        : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                    }`}
                  >
                    {label}
                  </button>
                );
              })}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {reportDatePreset === 'scope' && reportScope === 'six_month' && (
                <select
                  aria-label="Six-month reporting period"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                  value={sixMonthKey}
                  onChange={e => setSixMonthKey(e.target.value)}
                >
                  {availableSixMonths.map(p => (
                    <option key={p.key} value={p.key}>
                      {p.label} {p.isCompleted ? '· Completed' : '· Current'}
                    </option>
                  ))}
                </select>
              )}

              {(reportDatePreset === 'today' || reportDatePreset === 'yesterday' || (reportDatePreset === 'scope' && reportScope === 'daily')) && (
                <input
                  aria-label="Report day"
                  type="date"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                  value={reportDate}
                  onChange={e => {
                    if (e.target.value) {
                      setReportDatePreset('scope');
                      setReportScope('daily');
                      setReportDate(e.target.value);
                    }
                  }}
                />
              )}

              {(reportDatePreset === 'this_month' || reportDatePreset === 'last_month' || (reportDatePreset === 'scope' && reportScope === 'monthly')) && (
                <input
                  aria-label="Report month"
                  type="month"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                  value={reportMonth}
                  onChange={e => {
                    if (e.target.value) {
                      setReportDatePreset('scope');
                      setReportScope('monthly');
                      setReportMonth(e.target.value);
                    }
                  }}
                />
              )}

              {reportDatePreset === 'custom' && (
                <div className="flex flex-wrap items-center gap-2">
                  <input
                    aria-label="Custom report start date"
                    type="date"
                    className={`${input} min-h-9 w-auto rounded-lg px-2.5 py-1.5 text-xs`}
                    value={reportCustomRange.from}
                    onChange={e => e.target.value && setReportCustomRange(r => ({ ...r, from: e.target.value }))}
                  />
                  <span className="text-xs text-slate-400">to</span>
                  <input
                    aria-label="Custom report end date"
                    type="date"
                    className={`${input} min-h-9 w-auto rounded-lg px-2.5 py-1.5 text-xs`}
                    value={reportCustomRange.to}
                    onChange={e => e.target.value && setReportCustomRange(r => ({ ...r, to: e.target.value }))}
                  />
                </div>
              )}

              {!isDefaultPeriod && (
                <button
                  type="button"
                  className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
                  onClick={resetReportFilters}
                >
                  <Icon name="close" className="h-3.5 w-3.5" />
                  Reset
                </button>
              )}
            </div>
          </div>
        </section>

        {apiReportError && (
          <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
            <span>{apiReportError}</span>
            <button
              type="button"
              onClick={() => void loadApiPeriodReport()}
              className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
            >
              Retry
            </button>
          </div>
        )}

        {apiExportError && (
          <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
            <span>{apiExportError}</span>
            <button
              type="button"
              onClick={() => setApiExportError(null)}
              className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
            >
              Dismiss
            </button>
          </div>
        )}

        {apiReportLoading && (
          <div role="status" className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-medium text-slate-500">
            Loading period report...
          </div>
        )}

        {/* B. 6 Overview Summary Cards */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Net Sales</p>
            <p className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">{money(netSales)}</p>
            <p className="mt-1 text-[11px] text-slate-500">
              {counts?.active_invoices ?? 0} active · {counts?.returned_invoices ?? 0} ret
            </p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Total Purchases</p>
            <p className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">{money(purchaseTotal)}</p>
            <p className="mt-1 text-[11px] text-slate-500">Gross sales: {money(grossSales)}</p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Known Gross Profit</p>
            <p className={`mt-1 font-mono text-lg font-bold tabular-nums ${knownGrossProfit >= 0 ? 'text-emerald-700' : 'text-rose-600'}`}>
              {money(knownGrossProfit)}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              {isGpComplete ? `COGS: ${money(knownCogs)}` : `${unknownCostItemsCount} item(s) missing cost`}
            </p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Returns &amp; Discounts</p>
            <p className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">{money(returnsTotal)}</p>
            <p className="mt-1 text-[11px] text-slate-500">Discounts: {money(totalDiscount)}</p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">GST Collected</p>
            <p className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">{money(totalTax)}</p>
            <p className="mt-1 text-[11px] text-slate-500">Ex-GST: {money(netSalesExclTax)}</p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Closing Valuation</p>
            <p className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">{money(closingValuation)}</p>
            <p className="mt-1 text-[11px] text-slate-500">{closingUnits.toLocaleString()} closing units</p>
          </div>
        </div>

        {/* Report Section Tabs */}
        <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-slate-200/90 bg-white p-1.5 shadow-2xs">
          {reportSections.map(tab => {
            const active = report === tab;
            return (
              <button
                key={tab}
                type="button"
                aria-pressed={active}
                onClick={() => setReport(tab)}
                className={`inline-flex min-h-9 items-center gap-1.5 rounded-lg px-3 text-xs font-semibold transition cursor-pointer ${
                  active ? 'bg-blue-600 text-white shadow-2xs' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                <span>{tab}</span>
              </button>
            );
          })}
        </div>

        {/* C. Sales Overview */}
        {report === 'Sales overview' && (
          <div className="grid gap-4 lg:grid-cols-2">
            <section className="rounded-xl border border-slate-200/90 bg-white shadow-2xs">
              <div className="border-b border-slate-100 px-5 py-3.5">
                <h3 className="text-sm font-bold tracking-tight text-slate-900">Payment Method Breakdown</h3>
                <p className="mt-0.5 text-[11px] text-slate-500">Net sales by settlement mode (after returns)</p>
              </div>
              <div className="divide-y divide-slate-100 px-5 py-2 text-xs">
                {(['Cash', 'UPI', 'Card', 'Credit'] as const).map(mode => (
                  <div key={mode} className="flex items-center justify-between py-3">
                    <span className="font-semibold text-slate-700">{mode}</span>
                    <strong className="font-mono text-slate-900 tabular-nums">
                      {money(Number(paymentMethods?.[mode] ?? 0))}
                    </strong>
                  </div>
                ))}
              </div>
            </section>

            <section className="rounded-xl border border-slate-200/90 bg-white shadow-2xs">
              <div className="border-b border-slate-100 px-5 py-3.5">
                <h3 className="text-sm font-bold tracking-tight text-slate-900">Product Sales (Page {pagination?.page ?? 1})</h3>
                <p className="mt-0.5 text-[11px] text-slate-500">Net billed quantities and revenue</p>
              </div>
              <div className="divide-y divide-slate-100 px-5 py-2 text-xs">
                {productsList.filter(p => p.billed_qty > 0).length > 0 ? (
                  productsList
                    .filter(p => p.billed_qty > 0)
                    .map(p => (
                      <div key={p.product_id} className="flex items-center justify-between gap-2 py-2.5">
                        <div className="min-w-0">
                          <p className="truncate font-semibold text-slate-900">{p.name}</p>
                          <p className="font-mono text-[11px] text-slate-500">
                            {p.sku} · {p.billed_qty} sold
                          </p>
                        </div>
                        <strong className="font-mono text-slate-900 tabular-nums">{money(Number(p.sales_revenue))}</strong>
                      </div>
                    ))
                ) : (
                  <p className="py-8 text-center text-xs text-slate-500">No product sales recorded in this period.</p>
                )}
              </div>
            </section>
          </div>
        )}

        {/* D. Purchase Reports */}
        {report === 'Purchase reports' && (
          <section className="rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-3.5">
              <div>
                <h3 className="text-sm font-bold tracking-tight text-slate-900">Inward Purchase Summary</h3>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Total period purchases: <strong className="font-mono text-slate-800">{money(purchaseTotal)}</strong>
                </p>
              </div>
              <button
                type="button"
                disabled={apiExportingType !== null}
                className={secondary}
                onClick={() => void handleReportCsvExport('purchases')}
              >
                <Icon name="download" className="h-4 w-4" />
                {apiExportingType === 'purchases' ? 'Exporting...' : 'Export Purchases CSV'}
              </button>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full whitespace-nowrap text-left text-xs">
                <thead className="bg-slate-50/90 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-4 py-3">Product / SKU</th>
                    <th className="px-4 py-3 text-right">Units Purchased</th>
                    <th className="px-4 py-3 text-right">Purchase Value</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {productsList.filter(p => p.incoming_purchases > 0).map(p => (
                    <tr key={p.product_id} className="hover:bg-slate-50/70">
                      <td className="px-4 py-3">
                        <p className="font-bold text-slate-900">{p.name}</p>
                        <p className="font-mono text-[11px] text-slate-500">{p.sku}</p>
                      </td>
                      <td className="px-4 py-3 text-right font-mono tabular-nums">{p.incoming_purchases}</td>
                      <td className="px-4 py-3 text-right font-mono font-bold tabular-nums">{money(Number(p.purchase_value))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {productsList.filter(p => p.incoming_purchases > 0).length === 0 && (
                <p className="p-8 text-center text-xs text-slate-500">No inward purchases recorded in this period.</p>
              )}
            </div>
          </section>
        )}

        {/* E. Stock Valuation & Reconciliation */}
        {report === 'Stock valuation' && (
          <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-5 py-4">
              <div>
                <h3 className="text-sm font-bold tracking-tight text-slate-900">Product-Wise Stock Reconciliation</h3>
                <p className="mt-0.5 text-xs text-slate-500">
                  Opening + Incoming − Outgoing = Closing · Closing Val: {money(closingValuation)}
                </p>
              </div>
              <Badge tone="blue">{pagination?.total ?? productsList.length} products</Badge>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full whitespace-nowrap text-left text-xs">
                <thead className="bg-slate-50/90 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  <tr>
                    {[
                      'Product / SKU',
                      'Opening',
                      'Purchases',
                      'Restocks',
                      'Returns',
                      'Adj+',
                      'Total In',
                      'Sales Out',
                      'Adj−',
                      'Total Out',
                      'Closing',
                      'Closing Val',
                    ].map(h => (
                      <th key={h} className={`px-4 py-3 ${h === 'Product / SKU' ? '' : 'text-right'}`}>
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {productsList.map(r => (
                    <tr key={r.product_id} className="transition-colors hover:bg-slate-50/70">
                      <td className="px-4 py-3">
                        <p className="font-bold text-slate-900">{r.name}</p>
                        <p className="font-mono text-[11px] text-slate-500">
                          {r.sku} · {r.category}
                        </p>
                      </td>
                      <td className="px-4 py-3 text-right font-mono font-semibold text-slate-700 tabular-nums">{r.opening_stock}</td>
                      <td className="px-4 py-3 text-right font-mono text-slate-600 tabular-nums">{r.incoming_purchases}</td>
                      <td className="px-4 py-3 text-right font-mono text-slate-600 tabular-nums">{r.incoming_restocks}</td>
                      <td className="px-4 py-3 text-right font-mono text-slate-600 tabular-nums">{r.incoming_returns}</td>
                      <td className="px-4 py-3 text-right font-mono text-slate-600 tabular-nums">{r.incoming_other}</td>
                      <td className="px-4 py-3 text-right font-mono font-bold text-emerald-700 tabular-nums">+{r.incoming_total}</td>
                      <td className="px-4 py-3 text-right font-mono text-slate-600 tabular-nums">{r.outgoing_sales}</td>
                      <td className="px-4 py-3 text-right font-mono text-slate-600 tabular-nums">{r.outgoing_adjustments}</td>
                      <td className="px-4 py-3 text-right font-mono font-bold text-rose-700 tabular-nums">-{r.outgoing_total}</td>
                      <td className="px-4 py-3 text-right font-mono font-extrabold text-slate-900 tabular-nums">{r.closing_stock}</td>
                      <td className="px-4 py-3 text-right font-mono font-bold text-slate-800 tabular-nums">{money(Number(r.closing_valuation))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {!apiReportLoading && productsList.length === 0 && (
                <p className="p-8 text-center text-xs text-slate-500">No reconciliation products found for this period.</p>
              )}
            </div>
            {pagination && pagination.pages > 1 && (
              <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50/50 px-4 py-2.5 text-[11px] text-slate-500">
                <span>
                  Page <strong className="font-mono text-slate-700">{pagination.page}</strong> of{' '}
                  <strong className="font-mono text-slate-700">{pagination.pages}</strong>
                </span>
                <div className="inline-flex gap-1.5">
                  <button
                    type="button"
                    disabled={apiReportPage <= 1 || apiReportLoading}
                    onClick={() => setApiReportPage(p => Math.max(1, p - 1))}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                  >
                    Previous
                  </button>
                  <button
                    type="button"
                    disabled={apiReportPage >= pagination.pages || apiReportLoading}
                    onClick={() => setApiReportPage(p => Math.min(pagination.pages, p + 1))}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </section>
        )}

        {/* F. Estimated Gross Profit */}
        {report === 'Estimated gross profit' && (
          <section className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-2xs space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-sm font-bold tracking-tight text-slate-900">Gross Profit Analysis</h3>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  Computed from historical invoice item cost snapshots (no current-cost substitution)
                </p>
              </div>
              <Badge tone={isGpComplete ? 'green' : 'amber'}>
                {isGpComplete ? 'Complete Cost Data' : `${unknownCostItemsCount} Unknown Cost Item(s)`}
              </Badge>
            </div>
            <div className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3.5">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Net Sales (Ex-GST)</p>
                <p className="mt-1 font-mono text-base font-bold text-slate-900">{money(netSalesExclTax)}</p>
              </div>
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3.5">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Known COGS</p>
                <p className="mt-1 font-mono text-base font-bold text-slate-900">{money(knownCogs)}</p>
              </div>
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3.5">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Known Gross Profit</p>
                <p className={`mt-1 font-mono text-base font-bold ${knownGrossProfit >= 0 ? 'text-emerald-700' : 'text-rose-600'}`}>
                  {money(knownGrossProfit)}
                </p>
              </div>
            </div>
          </section>
        )}

        {/* G. Six-Month Report */}
        {report === 'Six-month report' && (
          <section className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-2xs space-y-3 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div>
                <h3 className="text-sm font-bold tracking-tight text-slate-900">
                  Period Financial Summary {periodMeta ? `· ${periodMeta.label}` : ''}
                </h3>
                <p className="mt-0.5 text-[11px] text-slate-500">
                  {existingArchive
                    ? `Archived as ${existingArchive.archive_code}`
                    : periodMeta?.scope === 'six_month' && periodMeta?.is_completed
                    ? 'Completed six-month period ready for non-destructive archival'
                    : 'Non-destructive six-month archive snapshot'}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  disabled={apiExportingType !== null}
                  className={secondary}
                  onClick={() => void handleReportCsvExport('reconciliation')}
                >
                  <Icon name="download" className="h-4 w-4" />
                  {apiExportingType === 'reconciliation' ? 'Exporting...' : 'Export Reconciliation CSV'}
                </button>
                {existingArchive ? (
                  <button
                    type="button"
                    className={primary}
                    onClick={() => void openApiArchiveDetail(existingArchive.id)}
                  >
                    View Archive
                  </button>
                ) : (
                  admin &&
                  periodMeta?.scope === 'six_month' &&
                  periodMeta?.is_completed && (
                    <button
                      type="button"
                      className={primary}
                      onClick={() => void openApiArchiveCreateModal(periodMeta.key)}
                    >
                      Archive Period
                    </button>
                  )
                )}
              </div>
            </div>
            <div className="grid gap-3 sm:grid-cols-4">
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Gross Sales</p>
                <p className="mt-1 font-mono text-sm font-bold text-slate-900">{money(grossSales)}</p>
              </div>
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Returns</p>
                <p className="mt-1 font-mono text-sm font-bold text-rose-600">-{money(returnsTotal)}</p>
              </div>
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Net Sales</p>
                <p className="mt-1 font-mono text-sm font-bold text-slate-900">{money(netSales)}</p>
              </div>
              <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Purchases</p>
                <p className="mt-1 font-mono text-sm font-bold text-slate-900">{money(purchaseTotal)}</p>
              </div>
            </div>
          </section>
        )}

        {/* G2. Archived Six-Month Periods */}
        {report === 'Archived periods' && (() => {
          const archiveYears = Array.from(
            new Set(apiArchives.map(a => a.period_key.slice(0, 4)).filter(Boolean))
          ).sort((a, b) => b.localeCompare(a));
          const hasArchiveFilters = Boolean(
            archiveSearch.trim() || archiveYearFilter !== 'All years' || archiveSort !== 'newest'
          );
          const resetArchiveFilters = () => {
            setArchiveSearch('');
            setArchiveYearFilter('All years');
            setArchiveSort('newest');
            setApiArchivesPage(1);
          };

          return (
            <div className="space-y-4">
              <section className="rounded-xl border border-slate-200/90 bg-white p-4 shadow-2xs">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-base font-bold tracking-tight text-slate-900">Archive Management</h3>
                      <Badge tone="slate">{apiArchivesPagination.total.toLocaleString()} archived</Badge>
                    </div>
                    <p className="mt-0.5 text-xs text-slate-500">
                      Read-only six-month snapshots · Original invoices, purchases, and movements remain preserved
                    </p>
                  </div>
                  {admin && apiPendingArchives.length > 0 && (
                    <button
                      type="button"
                      className={primary}
                      onClick={() => void openApiArchiveCreateModal(apiPendingArchives[0].key)}
                    >
                      Archive {apiPendingArchives[0].key}
                    </button>
                  )}
                </div>
              </section>

              {apiArchivesError && (
                <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
                  <span>{apiArchivesError}</span>
                  <button
                    type="button"
                    onClick={() => void loadApiArchives()}
                    className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                  >
                    Retry
                  </button>
                </div>
              )}

              {apiArchiveDownloadError && (
                <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
                  <span>{apiArchiveDownloadError}</span>
                  <button
                    type="button"
                    onClick={() => setApiArchiveDownloadError(null)}
                    className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                  >
                    Dismiss
                  </button>
                </div>
              )}

              {apiArchivesLoading && (
                <div role="status" className="rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-xs font-medium text-slate-500">
                  Loading archived periods...
                </div>
              )}

              <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
                <div className="flex flex-col gap-2.5 border-b border-slate-100 p-4 sm:flex-row sm:flex-wrap sm:items-center">
                  <div className="relative min-w-0 flex-1 sm:min-w-56">
                    <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                    <input
                      aria-label="Search archives"
                      className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                      placeholder="Search by period label, archive code, or notes..."
                      value={archiveSearch}
                      onChange={e => setArchiveSearch(e.target.value)}
                    />
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      aria-label="Filter archive year"
                      className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                      value={archiveYearFilter}
                      onChange={e => setArchiveYearFilter(e.target.value)}
                    >
                      <option value="All years">All years</option>
                      {archiveYears.map(yr => (
                        <option key={yr} value={yr}>{yr}</option>
                      ))}
                    </select>

                    <select
                      aria-label="Sort archives"
                      className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                      value={archiveSort}
                      onChange={e => setArchiveSort(e.target.value as 'newest' | 'oldest')}
                    >
                      <option value="newest">Newest first</option>
                      <option value="oldest">Oldest first</option>
                    </select>

                    {hasArchiveFilters && (
                      <button
                        type="button"
                        className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
                        onClick={resetArchiveFilters}
                      >
                        <Icon name="close" className="h-3.5 w-3.5" />
                        Reset
                      </button>
                    )}
                  </div>
                </div>

                <div className="overflow-x-auto">
                  {apiArchives.length > 0 ? (
                    <table className="w-full min-w-[820px] text-left text-xs sm:text-sm">
                      <thead className="border-b border-slate-100 bg-slate-50/90 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                        <tr>
                          <th className="px-4 py-3">Period</th>
                          <th className="px-4 py-3">Archived By / Date</th>
                          <th className="px-4 py-3 text-right">Net Sales</th>
                          <th className="px-4 py-3 text-right">Purchases</th>
                          <th className="px-4 py-3 text-right">Known Profit</th>
                          <th className="px-4 py-3">Status</th>
                          <th className="px-4 py-3 text-right">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {apiArchives.map(arc => (
                          <tr key={arc.id} className="transition-colors hover:bg-slate-50/70">
                            <td className="px-4 py-3.5 align-top">
                              <p className="font-semibold text-slate-900">{arc.period_label}</p>
                              <p className="mt-0.5 font-mono text-[11px] text-slate-500">
                                {arc.archive_code} · {arc.period_key}
                              </p>
                              {arc.notes && <p className="mt-0.5 text-[11px] text-slate-500">{arc.notes}</p>}
                            </td>
                            <td className="px-4 py-3.5 align-top whitespace-nowrap text-xs text-slate-600">
                              <p className="font-medium text-slate-800">
                                {arc.archived_at ? dateLabel(arc.archived_at) : '—'}
                              </p>
                              <p className="mt-0.5 text-[11px] text-slate-400">by {arc.archived_by_role}</p>
                            </td>
                            <td className="px-4 py-3.5 align-top whitespace-nowrap text-right font-mono font-bold text-slate-900 tabular-nums">
                              {money(Number(arc.totals.net_sales))}
                            </td>
                            <td className="px-4 py-3.5 align-top whitespace-nowrap text-right font-mono text-slate-700 tabular-nums">
                              {money(Number(arc.totals.purchase_total))}
                            </td>
                            <td className="px-4 py-3.5 align-top whitespace-nowrap text-right font-mono font-bold text-emerald-700 tabular-nums">
                              {money(Number(arc.totals.known_gross_profit))}
                            </td>
                            <td className="px-4 py-3.5 align-top whitespace-nowrap">
                              <Badge tone="green">Preserved</Badge>
                            </td>
                            <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                              <div className="inline-flex flex-wrap items-center justify-end gap-1.5">
                                <button
                                  type="button"
                                  className="inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50/60 hover:text-blue-700 cursor-pointer"
                                  onClick={() => void openApiArchiveDetail(arc.id, arc)}
                                >
                                  View
                                </button>
                                <button
                                  type="button"
                                  disabled={apiArchiveDownloadingId !== null}
                                  className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                                  onClick={() => void handleArchiveBackupDownload(arc.id, arc.archive_code)}
                                >
                                  <Icon name="download" className="h-3.5 w-3.5" />
                                  {apiArchiveDownloadingId === arc.id ? 'Downloading...' : 'JSON Backup'}
                                </button>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  ) : !apiArchivesLoading && !apiArchivesError ? (
                    <div className="px-6 py-12 text-center text-xs text-slate-500">
                      <p className="text-sm font-semibold text-slate-700">
                        {hasArchiveFilters ? 'No archived periods match your filters' : 'No archived six-month periods yet'}
                      </p>
                      <p className="mt-1">
                        {hasArchiveFilters
                          ? 'Try clearing your search or year filter.'
                          : 'When a six-month cycle completes, review and confirm archiving without deleting underlying records.'}
                      </p>
                      {hasArchiveFilters && (
                        <button
                          type="button"
                          className="mt-3 inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                          onClick={resetArchiveFilters}
                        >
                          Reset Filters
                        </button>
                      )}
                    </div>
                  ) : null}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/50 px-4 py-2.5 text-[11px] text-slate-500">
                  <span>
                    Showing <strong className="font-mono text-slate-700">{apiArchives.length}</strong> of{' '}
                    <strong className="font-mono text-slate-700">{apiArchivesPagination.total}</strong> archived periods
                  </span>
                  {apiArchivesPagination.pages > 1 && (
                    <div className="inline-flex items-center gap-1.5">
                      <button
                        type="button"
                        disabled={apiArchivesPage <= 1 || apiArchivesLoading}
                        onClick={() => setApiArchivesPage(p => Math.max(1, p - 1))}
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                      >
                        Previous
                      </button>
                      <span className="font-mono text-[11px] text-slate-600">
                        Page {apiArchivesPagination.page} of {apiArchivesPagination.pages}
                      </span>
                      <button
                        type="button"
                        disabled={apiArchivesPage >= apiArchivesPagination.pages || apiArchivesLoading}
                        onClick={() => setApiArchivesPage(p => Math.min(apiArchivesPagination.pages, p + 1))}
                        className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                      >
                        Next
                      </button>
                    </div>
                  )}
                </div>
              </section>
            </div>
          );
        })()}

        {/* H. All 11 Backend CSV Exports */}
        {report === 'CSV Exports' && (
          <section className="rounded-xl border border-slate-200/90 bg-white p-5 shadow-2xs space-y-4">
            <div className="border-b border-slate-100 pb-3">
              <h3 className="text-sm font-bold tracking-tight text-slate-900">Server-Generated CSV Exports (11 Types)</h3>
              <p className="mt-0.5 text-xs text-slate-500">
                Authenticated downloads via backend reporting engine for {periodMeta?.label ?? 'selected period'}.
              </p>
            </div>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {allCsvExports.map(item => {
                const isExporting = apiExportingType === item.type;
                return (
                  <div
                    key={item.type}
                    className="flex flex-col justify-between gap-3 rounded-xl border border-slate-200/90 bg-slate-50/50 p-3.5"
                  >
                    <div>
                      <div className="flex items-center justify-between gap-2">
                        <p className="text-xs font-bold text-slate-900">{item.title}</p>
                        {item.restrictedForViewer && (
                          <Badge tone={admin ? 'slate' : 'amber'}>Owner/Admin</Badge>
                        )}
                      </div>
                      <p className="mt-1 text-[11px] text-slate-500">{item.desc}</p>
                    </div>
                    <button
                      type="button"
                      disabled={apiExportingType !== null}
                      onClick={() => void handleReportCsvExport(item.type)}
                      className={`${secondary} w-full justify-center`}
                    >
                      <Icon name="download" className="h-3.5 w-3.5" />
                      {isExporting ? 'Exporting...' : `Export ${item.type}`}
                    </button>
                  </div>
                );
              })}
            </div>
          </section>
        )}
      </div>
    );
  }

  function renderPurchases() {
    const pagePurchaseValue = apiPurchases.reduce((acc, p) => acc + p.totalAmount, 0);
    const pagePurchasedUnits = apiPurchases.reduce((acc, p) => acc + p.totalUnits, 0);
    const filterSupplierOptions = mergeSelectedOption(
      purchaseFilterSuppliers,
      [purchaseFilterSelectedSupplierCache]
    );
    const hasActiveFilters = Boolean(
      search.trim() || purchaseDateFilter || purchaseSupplierFilter || purchaseFilterSupplierQuery.trim()
    );
    const resetPurchaseFilters = () => {
      setSearch('');
      setPurchaseDateFilter('');
      setPurchaseSupplierFilter('');
      setPurchaseFilterSupplierQuery('');
      setPurchaseFilterSelectedSupplierCache(null);
      setPurchaseFilterSupplierError(null);
    };

    return (
      <div className="space-y-4">
        {/* A. Purchase Summary Cards */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Total Purchases</p>
            <p className="mt-1 font-mono text-xl font-bold text-slate-900 tabular-nums">
              {apiPurchasesPagination.total.toLocaleString()}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              {pagePurchasedUnits.toLocaleString()} units on current page
            </p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Page Purchase Value</p>
            <p className="mt-1 font-mono text-xl font-bold text-slate-900 tabular-nums">
              {money(pagePurchaseValue)}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">Sum of displayed purchase orders</p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Active Suppliers</p>
            <p className="mt-1 font-mono text-xl font-bold text-blue-700 tabular-nums">
              {purchaseFilterSupplierPagination.total.toLocaleString()}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">Available for inward stock orders</p>
          </div>
        </div>

        {/* B. Search, Filters & Purchase History Table */}
        <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
          <div className="flex flex-col gap-2.5 border-b border-slate-100 p-4">
            <div className="flex flex-col gap-2.5 sm:flex-row sm:flex-wrap sm:items-center">
              <div className="relative min-w-0 flex-1 sm:min-w-60">
                <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                <input
                  aria-label="Search purchases"
                  className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                  value={search}
                  onChange={e => setSearch(e.target.value)}
                  placeholder="Search by purchase number or supplier..."
                />
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <input
                  aria-label="Search supplier filter"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-44`}
                  placeholder="Filter suppliers..."
                  value={purchaseFilterSupplierQuery}
                  onChange={e => setPurchaseFilterSupplierQuery(e.target.value)}
                />
                <select
                  aria-label="Filter purchase supplier"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                  value={purchaseSupplierFilter}
                  onChange={e => {
                    const nextId = e.target.value;
                    setPurchaseSupplierFilter(nextId);
                    if (!nextId) {
                      setPurchaseFilterSelectedSupplierCache(null);
                    } else {
                      const chosen = filterSupplierOptions.find(s => s.id === nextId) || null;
                      if (chosen) setPurchaseFilterSelectedSupplierCache(chosen);
                    }
                  }}
                >
                  <option value="">All suppliers</option>
                  {filterSupplierOptions.map(s => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </select>
                {purchaseFilterSupplierPagination.page < purchaseFilterSupplierPagination.pages && (
                  <button
                    type="button"
                    disabled={purchaseFilterSupplierLoading}
                    onClick={() =>
                      void searchPurchaseFilterSuppliers(
                        purchaseFilterSupplierQuery,
                        purchaseFilterSupplierPagination.page + 1,
                        true
                      )
                    }
                    className="inline-flex min-h-9 items-center rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-blue-600 hover:bg-blue-50 disabled:opacity-50 cursor-pointer"
                  >
                    Load more suppliers
                  </button>
                )}
                <input
                  type="date"
                  aria-label="Filter purchase date"
                  className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                  value={purchaseDateFilter}
                  onChange={e => setPurchaseDateFilter(e.target.value)}
                />
                {hasActiveFilters && (
                  <button
                    type="button"
                    className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
                    onClick={resetPurchaseFilters}
                  >
                    <Icon name="close" className="h-3.5 w-3.5" />
                    Reset
                  </button>
                )}
              </div>
            </div>

            {purchaseFilterSupplierLoading && (
              <p className="text-[11px] text-slate-500" role="status">
                Searching suppliers...
              </p>
            )}

            {!purchaseFilterSupplierLoading && !purchaseFilterSupplierError && purchaseFilterSuppliers.length === 0 && purchaseFilterSupplierQuery.trim() && (
              <p className="text-[11px] font-medium text-slate-500">No matching suppliers found for filter.</p>
            )}

            {purchaseFilterSupplierError && (
              <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                <span>{purchaseFilterSupplierError}</span>
                <button
                  type="button"
                  onClick={() => void searchPurchaseFilterSuppliers(purchaseFilterSupplierQuery, 1, false)}
                  className="rounded border border-red-200 bg-white px-2 py-0.5 text-[11px] font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                >
                  Retry
                </button>
              </div>
            )}
          </div>

          {apiPurchasesError && (
            <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
              <span>{apiPurchasesError}</span>
              <button
                type="button"
                onClick={() => void loadApiPurchases()}
                className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full min-w-[700px] text-left text-xs sm:text-sm">
              <thead className="border-b border-slate-100 bg-slate-50/90 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-3">Purchase Number</th>
                  <th className="px-4 py-3">Supplier</th>
                  <th className="px-4 py-3">Purchase Date</th>
                  <th className="px-4 py-3">Items / Qty</th>
                  <th className="px-4 py-3 text-right">Total Amount</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {apiPurchases.map(p => (
                  <tr key={p.id} className="transition-colors hover:bg-slate-50/70">
                    <td className="px-4 py-3.5 align-top">
                      <span className="font-mono text-xs font-bold text-blue-600">{p.purchaseNumber}</span>
                      <p className="mt-0.5 text-xs font-medium text-slate-600">
                        {p.items[0]?.productName || 'Purchase items'}
                        {p.itemCount > 1 ? ` +${p.itemCount - 1} more` : ''}
                      </p>
                    </td>
                    <td className="px-4 py-3.5 align-top font-semibold text-slate-800">{p.supplierName}</td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap text-xs text-slate-600">
                      {p.purchasedAt ? dateLabel(p.purchasedAt) : '—'}
                    </td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap">
                      <Badge tone="green">
                        {p.itemCount} {p.itemCount === 1 ? 'item' : 'items'} · +{p.totalUnits} units
                      </Badge>
                    </td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap text-right font-mono font-bold text-slate-900 tabular-nums">
                      {money(p.totalAmount)}
                    </td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                      <button
                        type="button"
                        className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50/60 hover:text-blue-700 cursor-pointer"
                        onClick={() => void openPurchaseDetails(p)}
                      >
                        Details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {apiPurchasesLoading && !apiPurchases.length && (
              <div className="px-6 py-10 text-center text-xs text-slate-500" role="status">
                Loading purchases...
              </div>
            )}

            {!apiPurchasesLoading && !apiPurchasesError && !apiPurchases.length && (
              <div className="px-6 py-12 text-center">
                <p className="text-sm font-semibold text-slate-700">No purchase orders match your current filters</p>
                <p className="mt-1 text-xs text-slate-500">
                  {hasActiveFilters
                    ? 'Try clearing your search term or selected filters.'
                    : 'Use Record Purchase above to log your first incoming supplier shipment.'}
                </p>
                {hasActiveFilters && (
                  <button
                    type="button"
                    className="mt-3 inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                    onClick={resetPurchaseFilters}
                  >
                    Reset Filters
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/50 px-4 py-2.5 text-[11px] text-slate-500">
            <span>
              Showing <strong className="font-mono text-slate-700">{apiPurchases.length}</strong> of{' '}
              <strong className="font-mono text-slate-700">{apiPurchasesPagination.total}</strong> purchase records
            </span>
            <div className="flex items-center gap-2">
              {hasActiveFilters && <span className="font-medium text-blue-600">Filters active</span>}
              {apiPurchasesPagination.pages > 1 && (
                <div className="inline-flex items-center gap-1.5">
                  <button
                    type="button"
                    disabled={apiPurchasesPage <= 1 || apiPurchasesLoading}
                    onClick={() => setApiPurchasesPage(p => Math.max(1, p - 1))}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                  >
                    Previous
                  </button>
                  <span className="font-mono text-[11px] text-slate-600">
                    Page {apiPurchasesPagination.page} of {apiPurchasesPagination.pages}
                  </span>
                  <button
                    type="button"
                    disabled={apiPurchasesPage >= apiPurchasesPagination.pages || apiPurchasesLoading}
                    onClick={() => setApiPurchasesPage(p => Math.min(apiPurchasesPagination.pages, p + 1))}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                  >
                    Next
                  </button>
                </div>
              )}
            </div>
          </div>
        </section>
      </div>
    );
  }

  function purchaseTable(list = store.purchases, subtitle = 'All incoming purchase shipments from parts distributors') {
    return (
      <Panel title="Supplier Inward Invoices" subtitle={subtitle}>
        <div className="overflow-x-auto">
          <table className="w-full whitespace-nowrap text-left text-sm">
            <thead className="bg-slate-50/90 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <tr>
                {['Shipment No.', 'Distributor / Supplier', 'Part Received', 'Qty', 'Total Purchase', 'Received Date'].map(
                  h => (
                    <th key={h} className="px-6 py-3.5">
                      {h}
                    </th>
                  )
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {list.map(p => (
                <tr key={p.id} className="transition-colors hover:bg-slate-50/60">
                  <td className="px-6 py-4 font-mono font-bold text-blue-600">{p.id}</td>
                  <td className="px-6 py-4 font-medium text-slate-800">{p.supplier}</td>
                  <td className="px-6 py-4 text-xs font-semibold text-slate-700">{p.product}</td>
                  <td className="px-6 py-4 font-mono font-bold text-slate-900">+{p.quantity}</td>
                  <td className="px-6 py-4 font-mono font-bold text-slate-900">{money(p.total)}</td>
                  <td className="px-6 py-4 text-xs text-slate-500">{dateLabel(p.date)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!list.length && (
            <p className="p-8 text-center text-xs text-slate-500">No purchase records in this selection.</p>
          )}
        </div>
      </Panel>
    );
  }

  function renderInvoices() {
    if (!canBill) {
      return (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-center text-sm font-semibold text-rose-700">
          You do not have permission to view invoice history.
        </div>
      );
    }

    const pageBilled = apiInvoices.reduce((acc, i) => acc + (Number(i.totalAmount) || 0), 0);
    const pageCollected = apiInvoices.reduce((acc, i) => acc + (Number(i.paidAmount) || 0), 0);
    const pageOutstanding = apiInvoices.reduce((acc, i) => acc + Math.max(0, Number(i.balanceDue) || 0), 0);
    const pageDueCount = apiInvoices.filter(i => i.paymentStatus !== 'paid').length;

    const hasActiveFilters = Boolean(
      search.trim() ||
        invoiceDateFromFilter ||
        invoiceDateToFilter ||
        invoicePaymentStatusFilter ||
        invoiceReturnStatusFilter
    );

    const resetInvoiceFilters = () => {
      setSearch('');
      setInvoiceDateFromFilter('');
      setInvoiceDateToFilter('');
      setInvoicePaymentStatusFilter('');
      setInvoiceReturnStatusFilter('');
      setApiInvoicesPage(1);
    };

    const paymentStatusTone = (status: InvoicePaymentStatus) =>
      status === 'paid' ? 'green' : status === 'partial' ? 'amber' : 'red';
    const paymentStatusLabel = (status: InvoicePaymentStatus) =>
      status === 'paid' ? 'Paid' : status === 'partial' ? 'Partial' : 'Unpaid';
    const returnStatusTone = (status: InvoiceReturnStatus) =>
      status === 'full' ? 'red' : status === 'partial' ? 'amber' : 'slate';
    const returnStatusLabel = (status: InvoiceReturnStatus) =>
      status === 'full' ? 'Full Return' : status === 'partial' ? 'Partial Return' : 'No Return';

    return (
      <div className="space-y-4">
        {/* A. Summary Cards */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Total Invoices</p>
            <p className="mt-1 font-mono text-xl font-bold text-slate-900 tabular-nums">
              {apiInvoicesPagination.total.toLocaleString()}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              Page summary: {apiInvoices.length} shown · {money(pageBilled)} billed ({money(pageCollected)} collected)
            </p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Page Outstanding</p>
            <p
              className={`mt-1 font-mono text-xl font-bold tabular-nums ${
                pageOutstanding > 0 ? 'text-rose-600' : 'text-slate-900'
              }`}
            >
              {money(pageOutstanding)}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              {pageDueCount} {pageDueCount === 1 ? 'invoice' : 'invoices'} due on this page
            </p>
          </div>
        </div>

        {/* B. Search, Filters & Invoice History Table */}
        <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
          <div className="flex flex-col gap-2.5 border-b border-slate-100 p-4 sm:flex-row sm:flex-wrap sm:items-center">
            <div className="relative min-w-0 flex-1 sm:min-w-56">
              <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                aria-label="Search invoices"
                className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                placeholder="Search by invoice number, customer name, or phone..."
                value={search}
                onChange={e => setSearch(e.target.value)}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <input
                type="date"
                aria-label="Filter start date"
                className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                value={invoiceDateFromFilter}
                onChange={e => setInvoiceDateFromFilter(e.target.value)}
              />

              <input
                type="date"
                aria-label="Filter end date"
                className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                value={invoiceDateToFilter}
                onChange={e => setInvoiceDateToFilter(e.target.value)}
              />

              <select
                aria-label="Filter payment status"
                className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                value={invoicePaymentStatusFilter}
                onChange={e => setInvoicePaymentStatusFilter(e.target.value as '' | InvoicePaymentStatus)}
              >
                <option value="">All payment statuses</option>
                <option value="paid">Paid</option>
                <option value="partial">Partial</option>
                <option value="unpaid">Unpaid</option>
              </select>

              <select
                aria-label="Filter return status"
                className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                value={invoiceReturnStatusFilter}
                onChange={e => setInvoiceReturnStatusFilter(e.target.value as '' | InvoiceReturnStatus)}
              >
                <option value="">All return statuses</option>
                <option value="none">No returns</option>
                <option value="partial">Partial return</option>
                <option value="full">Full return</option>
              </select>

              {hasActiveFilters && (
                <button
                  type="button"
                  className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
                  onClick={resetInvoiceFilters}
                >
                  <Icon name="close" className="h-3.5 w-3.5" />
                  Reset
                </button>
              )}
            </div>
          </div>

          {apiInvoicesError && (
            <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
              <span>{apiInvoicesError}</span>
              <button
                type="button"
                onClick={() => void loadApiInvoices()}
                className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          {apiInvoicesLoading && (
            <div role="status" className="px-4 py-3 text-xs font-medium text-slate-500">
              Loading invoices...
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-left text-xs sm:text-sm">
              <thead className="border-b border-slate-100 bg-slate-50/90 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-3">Invoice Number</th>
                  <th className="px-4 py-3">Customer</th>
                  <th className="px-4 py-3">Invoice Date</th>
                  <th className="px-4 py-3">Items / Quantity</th>
                  <th className="px-4 py-3">Payment Method</th>
                  <th className="px-4 py-3 text-right">Total Amount</th>
                  <th className="px-4 py-3">Payment Status</th>
                  <th className="px-4 py-3">Return Status</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {apiInvoices.map(i => {
                  const totalNum = Number(i.totalAmount) || 0;
                  const dueNum = Number(i.balanceDue) || 0;
                  return (
                    <tr key={i.id} className="transition-colors hover:bg-slate-50/70">
                      <td className="px-4 py-3.5 align-top whitespace-nowrap font-mono text-xs font-bold text-blue-600">
                        #{i.invoiceNumber}
                      </td>
                      <td className="px-4 py-3.5 align-top">
                        <p className="font-semibold text-slate-900">{i.customerName}</p>
                        {i.customerPhone && <p className="mt-0.5 font-mono text-[11px] text-slate-500">{i.customerPhone}</p>}
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap text-xs text-slate-600">
                        {i.issuedAt ? dateLabel(i.issuedAt) : '—'}
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap text-xs text-slate-700 tabular-nums">
                        {i.items.length} {i.items.length === 1 ? 'item' : 'items'} · {i.totalUnits}{' '}
                        {i.totalUnits === 1 ? 'unit' : 'units'}
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap">
                        <span className="rounded-md bg-slate-100 px-2 py-1 text-xs font-semibold text-slate-700">
                          {i.paymentMethod}
                        </span>
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                        <span className="font-mono font-bold text-slate-900 tabular-nums">{money(totalNum)}</span>
                        {dueNum > 0 && i.returnStatus !== 'full' && (
                          <p className="mt-0.5 font-mono text-[11px] text-rose-600 tabular-nums">
                            Due: {money(dueNum)}
                          </p>
                        )}
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap">
                        <Badge tone={paymentStatusTone(i.paymentStatus)}>
                          {paymentStatusLabel(i.paymentStatus)}
                        </Badge>
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap">
                        <Badge tone={returnStatusTone(i.returnStatus)}>
                          {returnStatusLabel(i.returnStatus)}
                        </Badge>
                      </td>
                      <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                        <button
                          type="button"
                          className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50/60 hover:text-blue-700 cursor-pointer"
                          onClick={() => void openApiInvoiceDetail(Number(i.id), i)}
                        >
                          View
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>

            {!apiInvoicesLoading && !apiInvoicesError && !apiInvoices.length && (
              <div className="px-6 py-12 text-center">
                <p className="text-sm font-semibold text-slate-700">
                  {apiInvoicesPagination.total === 0 && !hasActiveFilters
                    ? 'No invoices created yet'
                    : 'No invoices match your current filters'}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  {apiInvoicesPagination.total === 0 && !hasActiveFilters
                    ? 'Completed sales from Billing / POS will appear here.'
                    : 'Try clearing your search, date range, payment status, or return status filters.'}
                </p>
                {hasActiveFilters && (
                  <button
                    type="button"
                    className="mt-3 inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                    onClick={resetInvoiceFilters}
                  >
                    Reset Filters
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/50 px-4 py-2.5 text-[11px] text-slate-500">
            <span>
              Showing <strong className="font-mono text-slate-700">{apiInvoices.length}</strong> of{' '}
              <strong className="font-mono text-slate-700">{apiInvoicesPagination.total}</strong> invoices
            </span>
            {apiInvoicesPagination.pages > 1 && (
              <div className="inline-flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={apiInvoicesPage <= 1 || apiInvoicesLoading}
                  onClick={() => setApiInvoicesPage(p => Math.max(1, p - 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Previous
                </button>
                <span className="font-mono text-[11px] text-slate-600">
                  Page {apiInvoicesPagination.page} of {apiInvoicesPagination.pages}
                </span>
                <button
                  type="button"
                  disabled={apiInvoicesPage >= apiInvoicesPagination.pages || apiInvoicesLoading}
                  onClick={() => setApiInvoicesPage(p => Math.min(apiInvoicesPagination.pages, p + 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Next
                </button>
              </div>
            )}
          </div>
        </section>
      </div>
    );
  }

  function renderReturns() {
    if (!canBill) {
      return (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-6 text-center text-sm font-semibold text-rose-700">
          You do not have permission to view returns history.
        </div>
      );
    }

    const pageUnits = apiReturns.reduce((acc, r) => acc + r.totalUnits, 0);
    const pageRefunded = apiReturns.reduce((acc, r) => acc + (Number(r.refundAmount) || 0), 0);
    const hasActiveFilters = Boolean(
      search.trim() || returnTypeFilter || returnDateFromFilter || returnDateToFilter
    );

    const resetReturnFilters = () => {
      setSearch('');
      setReturnTypeFilter('');
      setReturnDateFromFilter('');
      setReturnDateToFilter('');
      setApiReturnsPage(1);
    };

    return (
      <div className="space-y-4">
        {/* A. Summary Cards */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Total Returns</p>
            <p className="mt-1 font-mono text-xl font-bold text-slate-900 tabular-nums">
              {apiReturnsPagination.total.toLocaleString()}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              Page summary: {apiReturns.length} shown · {pageUnits.toLocaleString()} units returned
            </p>
          </div>

          <div className="rounded-xl border border-slate-200/90 bg-white px-4 py-3.5 shadow-2xs">
            <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Page Refunded Value</p>
            <p
              className={`mt-1 font-mono text-xl font-bold tabular-nums ${
                pageRefunded > 0 ? 'text-rose-600' : 'text-slate-900'
              }`}
            >
              {money(pageRefunded)}
            </p>
            <div className="mt-1 flex items-center justify-between gap-2 text-[11px] text-slate-500">
              <span>Across returns on this page</span>
              {admin && (
                <button
                  type="button"
                  onClick={() => navigate('Invoices')}
                  className="font-semibold text-blue-600 hover:underline cursor-pointer"
                >
                  Open Invoices to Process Return →
                </button>
              )}
            </div>
          </div>
        </div>

        {/* B. Search, Filters & Returns Table */}
        <section className="min-w-0 rounded-xl border border-slate-200/90 bg-white shadow-2xs">
          <div className="flex flex-col gap-2.5 border-b border-slate-100 p-4 sm:flex-row sm:flex-wrap sm:items-center">
            <div className="relative min-w-0 flex-1 sm:min-w-56">
              <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                aria-label="Search returns"
                className={`${input} min-h-9 rounded-lg pl-9 text-xs`}
                placeholder="Search by invoice number, customer name, or notes..."
                value={search}
                onChange={e => setSearch(e.target.value)}
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <input
                type="date"
                aria-label="Filter return start date"
                className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                value={returnDateFromFilter}
                onChange={e => setReturnDateFromFilter(e.target.value)}
              />

              <input
                type="date"
                aria-label="Filter return end date"
                className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                value={returnDateToFilter}
                onChange={e => setReturnDateToFilter(e.target.value)}
              />

              <select
                aria-label="Filter return type"
                className={`${input} min-h-9 w-full rounded-lg px-3 py-1.5 text-xs sm:w-auto`}
                value={returnTypeFilter}
                onChange={e => setReturnTypeFilter(e.target.value as '' | 'full' | 'partial')}
              >
                <option value="">All return types</option>
                <option value="full">Full return</option>
                <option value="partial">Partial return</option>
              </select>

              {hasActiveFilters && (
                <button
                  type="button"
                  className="inline-flex min-h-9 items-center gap-1 rounded-lg border border-slate-200 bg-slate-50 px-3 text-xs font-semibold text-slate-600 transition hover:bg-slate-100 hover:text-slate-900 cursor-pointer"
                  onClick={resetReturnFilters}
                >
                  <Icon name="close" className="h-3.5 w-3.5" />
                  Reset
                </button>
              )}
            </div>
          </div>

          {apiReturnsError && (
            <div role="alert" className="mx-4 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
              <span>{apiReturnsError}</span>
              <button
                type="button"
                onClick={() => void loadApiReturns()}
                className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          {apiReturnsLoading && (
            <div role="status" className="px-4 py-3 text-xs font-medium text-slate-500">
              Loading returns...
            </div>
          )}

          <div className="overflow-x-auto">
            <table className="w-full min-w-[820px] text-left text-xs sm:text-sm">
              <thead className="border-b border-slate-100 bg-slate-50/90 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-4 py-3">Return ID</th>
                  <th className="px-4 py-3">Invoice Number</th>
                  <th className="px-4 py-3">Customer</th>
                  <th className="px-4 py-3">Return Date</th>
                  <th className="px-4 py-3">Items / Quantity</th>
                  <th className="px-4 py-3 text-right">Refund Amount</th>
                  <th className="px-4 py-3">Return Type</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {apiReturns.map(r => (
                  <tr key={r.id} className="transition-colors hover:bg-slate-50/70">
                    <td className="px-4 py-3.5 align-top whitespace-nowrap font-mono text-xs font-bold text-slate-700">
                      #RET-{r.id}
                    </td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap font-mono text-xs font-bold text-blue-600">
                      #{r.invoiceNumber}
                    </td>
                    <td className="px-4 py-3.5 align-top">
                      <p className="font-semibold text-slate-900">{r.customerName}</p>
                      {r.notes && <p className="mt-0.5 truncate max-w-56 text-[11px] text-slate-500">{r.notes}</p>}
                    </td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap text-xs text-slate-600">
                      {r.returnedAt ? dateLabel(r.returnedAt) : '—'}
                    </td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap text-xs text-slate-700 tabular-nums">
                      {r.items.length} {r.items.length === 1 ? 'line' : 'lines'} · {r.totalUnits}{' '}
                      {r.totalUnits === 1 ? 'unit' : 'units'}
                    </td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                      <span className="font-mono font-bold text-slate-900 tabular-nums">
                        {money(Number(r.refundAmount) || 0)}
                      </span>
                      {Number(r.balanceAdjusted) > 0 && (
                        <p className="mt-0.5 font-mono text-[11px] text-emerald-700 tabular-nums">
                          Bal adj: -{money(Number(r.balanceAdjusted))}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap">
                      <Badge tone={r.returnType === 'full' ? 'red' : 'amber'}>
                        {r.returnType === 'full' ? 'Full Return' : 'Partial Return'}
                      </Badge>
                    </td>
                    <td className="px-4 py-3.5 align-top whitespace-nowrap text-right">
                      <button
                        type="button"
                        className="inline-flex min-h-8 items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-semibold text-slate-700 transition hover:border-blue-300 hover:bg-blue-50/60 hover:text-blue-700 cursor-pointer"
                        onClick={() => void openApiReturnDetails(r)}
                      >
                        Details
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>

            {!apiReturnsLoading && !apiReturnsError && !apiReturns.length && (
              <div className="px-6 py-12 text-center">
                <p className="text-sm font-semibold text-slate-700">
                  {apiReturnsPagination.total === 0 && !hasActiveFilters
                    ? 'No returns recorded yet'
                    : 'No returns match your current filters'}
                </p>
                <p className="mt-1 text-xs text-slate-500">
                  {apiReturnsPagination.total === 0 && !hasActiveFilters
                    ? 'Processed partial and full invoice returns will appear here.'
                    : 'Try clearing your search, date range, or return type filter.'}
                </p>
                {hasActiveFilters && (
                  <button
                    type="button"
                    className="mt-3 inline-flex min-h-8 items-center rounded-lg border border-slate-200 bg-white px-3 text-xs font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                    onClick={resetReturnFilters}
                  >
                    Reset Filters
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/50 px-4 py-2.5 text-[11px] text-slate-500">
            <span>
              Showing <strong className="font-mono text-slate-700">{apiReturns.length}</strong> of{' '}
              <strong className="font-mono text-slate-700">{apiReturnsPagination.total}</strong> returns
            </span>
            {apiReturnsPagination.pages > 1 && (
              <div className="inline-flex items-center gap-1.5">
                <button
                  type="button"
                  disabled={apiReturnsPage <= 1 || apiReturnsLoading}
                  onClick={() => setApiReturnsPage(p => Math.max(1, p - 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Previous
                </button>
                <span className="font-mono text-[11px] text-slate-600">
                  Page {apiReturnsPagination.page} of {apiReturnsPagination.pages}
                </span>
                <button
                  type="button"
                  disabled={apiReturnsPage >= apiReturnsPagination.pages || apiReturnsLoading}
                  onClick={() => setApiReturnsPage(p => Math.min(apiReturnsPagination.pages, p + 1))}
                  className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 cursor-pointer"
                >
                  Next
                </button>
              </div>
            )}
          </div>
        </section>
      </div>
    );
  }

  function renderPage() {
    if (page === 'Dashboard') return renderDashboard();
    if (['Products', 'Inventory', 'Vehicle Compatibility'].includes(page)) return renderProducts();
    if (page === 'Billing / POS') return renderPOS();
    if (page === 'Barcode Stock Manager') return renderStock();
    if (page === 'Suppliers') return renderSuppliers();
    if (page === 'Customers') return renderCustomers();
    if (page === 'Reports') return renderReports();
    if (page === 'Purchases') return renderPurchases();
    if (page === 'Activity Logs') return renderActivityLogs();
    if (page === 'Invoices') return renderInvoices();
    if (page === 'Returns') return renderReturns();
    if (page === 'Team & Roles') {
      if (!admin) {
        return (
          <section className="rounded-xl border border-red-200 bg-red-50/70 p-6 text-sm text-red-800">
            <h2 className="text-base font-bold text-red-900">Access Restricted</h2>
            <p className="mt-1 text-xs text-red-700">
              Team &amp; Roles management is restricted to Shop Owners and Administrators.
            </p>
          </section>
        );
      }

      const isShopOwnerActor = authRole === 'Shop Owner';
      const activeOwnerCount = apiStaff.filter(m => m.role === 'Shop Owner' && m.is_active).length;
      const needle = search.trim().toLowerCase();

      const filteredStaff = apiStaff.filter(m => {
        if (staffStatusFilter === 'active' && !m.is_active) return false;
        if (staffStatusFilter === 'inactive' && m.is_active) return false;
        if (staffRoleFilter !== 'all' && m.role !== staffRoleFilter) return false;
        if (needle) {
          const hay = `${m.display_name} ${m.email ?? ''} ${m.role}`.toLowerCase();
          if (!hay.includes(needle)) return false;
        }
        return true;
      });

      const filteredInvitations = apiInvitations.filter(inv => {
        if (invitationStatusFilter !== 'all' && inv.status !== invitationStatusFilter) return false;
        if (needle) {
          const hay = `${inv.invited_name} ${inv.invited_email} ${inv.role} ${inv.status}`.toLowerCase();
          if (!hay.includes(needle)) return false;
        }
        return true;
      });

      const canManageMemberRole = (m: StaffMemberDto): boolean => {
        if (authUser && m.user_id === authUser.id) return false;
        if (m.role === 'Shop Owner') return false;
        if (isShopOwnerActor) return true;
        return authRole === 'Admin' && (m.role === 'Billing Staff' || m.role === 'Viewer');
      };

      const canToggleMemberStatus = (m: StaffMemberDto): boolean => {
        if (authUser && m.user_id === authUser.id && m.is_active) return false;
        if (m.role === 'Shop Owner') {
          if (m.is_active && activeOwnerCount <= 1) return false;
          return isShopOwnerActor;
        }
        if (isShopOwnerActor) return true;
        return authRole === 'Admin' && (m.role === 'Billing Staff' || m.role === 'Viewer');
      };

      const roleTone = (r: BackendRole) => {
        if (r === 'Shop Owner') return 'green' as const;
        if (r === 'Admin') return 'blue' as const;
        if (r === 'Billing Staff') return 'amber' as const;
        return 'slate' as const;
      };

      const inviteStatusTone = (st: StaffInvitationDto['status']) => {
        if (st === 'accepted') return 'green' as const;
        if (st === 'pending') return 'amber' as const;
        if (st === 'expired') return 'red' as const;
        return 'slate' as const;
      };

      const formatStaffTimestamp = (iso: string | null) => {
        if (!iso) return '—';
        const d = new Date(iso);
        return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('en-IN');
      };

      return (
        <div className="space-y-4">
          <section className="rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-6 py-4">
              <div>
                <h2 className="text-base font-bold tracking-tight text-slate-900">Team Members</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  {apiStaff.filter(s => s.is_active).length} active of {apiStaff.length} team memberships ·{' '}
                  {apiInvitations.filter(i => i.status === 'pending').length} pending invitations
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className={secondary}
                  disabled={apiStaffLoading}
                  onClick={() => void loadApiStaff()}
                >
                  {apiStaffLoading ? 'Refreshing...' : 'Refresh'}
                </button>
              </div>
            </div>

            <div className="grid gap-3 border-b border-slate-100 bg-slate-50/60 px-6 py-3 sm:grid-cols-4">
              <input
                type="search"
                className={input}
                placeholder="Search name, email, or role..."
                value={search}
                onChange={e => setSearch(e.target.value)}
              />
              <select
                aria-label="Filter team status"
                className={input}
                value={staffStatusFilter}
                onChange={e => setStaffStatusFilter(e.target.value as 'all' | 'active' | 'inactive')}
              >
                <option value="all">All statuses</option>
                <option value="active">Active only</option>
                <option value="inactive">Inactive only</option>
              </select>
              <select
                aria-label="Filter team role"
                className={input}
                value={staffRoleFilter}
                onChange={e => setStaffRoleFilter(e.target.value as 'all' | BackendRole)}
              >
                <option value="all">All roles</option>
                <option value="Shop Owner">Shop Owner</option>
                <option value="Admin">Admin</option>
                <option value="Billing Staff">Billing Staff</option>
                <option value="Viewer">Viewer</option>
              </select>
              <select
                aria-label="Filter invitation status"
                className={input}
                value={invitationStatusFilter}
                onChange={e =>
                  setInvitationStatusFilter(
                    e.target.value as 'all' | 'pending' | 'accepted' | 'revoked' | 'expired'
                  )
                }
              >
                <option value="all">All invitations</option>
                <option value="pending">Pending invitations</option>
                <option value="accepted">Accepted invitations</option>
                <option value="revoked">Revoked invitations</option>
                <option value="expired">Expired invitations</option>
              </select>
            </div>

            {staffActionError && (
              <div
                role="alert"
                className="mx-6 mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-xs text-red-700"
              >
                <span>{staffActionError}</span>
                <button
                  type="button"
                  className="font-semibold text-red-800 underline"
                  onClick={() => setStaffActionError(null)}
                >
                  Dismiss
                </button>
              </div>
            )}

            {apiStaffError && (
              <div
                role="alert"
                className="mx-6 my-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-700"
              >
                <span>{apiStaffError}</span>
                <button type="button" className={secondary} onClick={() => void loadApiStaff()}>
                  Retry
                </button>
              </div>
            )}

            {apiStaffLoading && apiStaff.length === 0 ? (
              <div className="px-6 py-10 text-center text-xs text-slate-500">
                Loading team members from server...
              </div>
            ) : !apiStaffError && filteredStaff.length === 0 ? (
              <div className="px-6 py-10 text-center text-xs text-slate-500">
                {apiStaff.length === 0
                  ? 'No team members found for this shop.'
                  : 'No team members match the current search or filters.'}
              </div>
            ) : (
              <div className="divide-y divide-slate-100">
                {filteredStaff.map(m => {
                  const isSelf = Boolean(authUser && m.user_id === authUser.id);
                  const roleAllowed = canManageMemberRole(m);
                  const statusAllowed = canToggleMemberStatus(m);
                  const isLastOwner = m.role === 'Shop Owner' && m.is_active && activeOwnerCount <= 1;

                  return (
                    <div key={m.id} className="flex flex-wrap items-center justify-between gap-4 px-6 py-4">
                      <div className="flex items-center gap-3.5">
                        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-blue-600 text-xs font-bold text-white">
                          {m.display_name
                            .split(' ')
                            .filter(Boolean)
                            .map(n => n[0])
                            .join('')
                            .slice(0, 2)
                            .toUpperCase() || 'TM'}
                        </span>
                        <div>
                          <div className="flex flex-wrap items-center gap-2">
                            <p className="text-sm font-bold text-slate-900">{m.display_name}</p>
                            {isSelf && <Badge tone="blue">You</Badge>}
                          </div>
                          <p className="text-xs text-slate-500">{m.email ?? 'No email on record'}</p>
                        </div>
                      </div>

                      <div className="flex flex-wrap items-center gap-2">
                        <Badge tone={roleTone(m.role)}>{m.role}</Badge>
                        <Badge tone={m.is_active ? 'green' : 'red'}>
                          {m.is_active ? 'Active' : 'Inactive'}
                        </Badge>
                        <button
                          type="button"
                          className={secondary}
                          onClick={() => void openApiStaffDetail(m.id, m)}
                        >
                          Details
                        </button>
                        <button
                          type="button"
                          className={secondary}
                          disabled={!roleAllowed}
                          title={
                            isSelf
                              ? 'You cannot change your own role.'
                              : m.role === 'Shop Owner'
                                ? 'Shop Owner role cannot be changed.'
                                : !roleAllowed
                                  ? 'Admins can only manage Billing Staff and Viewer roles.'
                                  : undefined
                          }
                          onClick={() => {
                            setStaffEditTarget(m);
                            setStaffEditMode('role');
                            setStaffEditNextRole(
                              m.role === 'Admin'
                                ? 'Admin'
                                : m.role === 'Viewer'
                                  ? 'Viewer'
                                  : 'Billing Staff'
                            );
                            setStaffEditError(null);
                            setModal('api_staff_confirm');
                          }}
                        >
                          Change Role
                        </button>
                        <button
                          type="button"
                          className={secondary}
                          disabled={!statusAllowed}
                          title={
                            isSelf && m.is_active
                              ? 'You cannot deactivate your own membership.'
                              : isLastOwner
                                ? 'Cannot deactivate the last active Shop Owner.'
                                : m.role === 'Shop Owner' && !isShopOwnerActor
                                  ? 'Only a Shop Owner can manage Shop Owner status.'
                                  : !statusAllowed
                                    ? 'Admins can only manage Billing Staff and Viewer memberships.'
                                    : undefined
                          }
                          onClick={() => {
                            setStaffEditTarget(m);
                            setStaffEditMode('status');
                            setStaffEditNextActive(!m.is_active);
                            setStaffEditError(null);
                            setModal('api_staff_confirm');
                          }}
                        >
                          {m.is_active ? 'Deactivate' : 'Activate'}
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-6 py-4">
              <div>
                <h2 className="text-base font-bold tracking-tight text-slate-900">Team Invitations</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Track pending, accepted, revoked, and expired invitations for this shop.
                </p>
              </div>
              <button type="button" className={primary} onClick={openInviteModal}>
                <Icon name="plus" />
                Invite Team Member
              </button>
            </div>

            {apiStaffLoading && apiInvitations.length === 0 ? (
              <div className="px-6 py-8 text-center text-xs text-slate-500">
                Loading invitations...
              </div>
            ) : filteredInvitations.length === 0 ? (
              <div className="px-6 py-8 text-center text-xs text-slate-500">
                {apiInvitations.length === 0
                  ? 'No invitations have been sent yet.'
                  : 'No invitations match the current filter.'}
              </div>
            ) : (
              <div className="divide-y divide-slate-100">
                {filteredInvitations.map(inv => {
                  const isPending = inv.status === 'pending';
                  const isExpiredNow = inv.expires_at ? new Date(inv.expires_at).getTime() <= Date.now() : false;
                  const canActOnInvite =
                    isPending &&
                    !isExpiredNow &&
                    (isShopOwnerActor || inv.role === 'Billing Staff' || inv.role === 'Viewer');

                  return (
                    <div key={inv.id} className="flex flex-wrap items-center justify-between gap-4 px-6 py-4">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="text-sm font-bold text-slate-900">{inv.invited_name}</p>
                          <Badge tone={roleTone(inv.role)}>{inv.role}</Badge>
                          <Badge tone={inviteStatusTone(inv.status)}>{inv.status}</Badge>
                        </div>
                        <p className="mt-0.5 text-xs text-slate-500">{inv.invited_email}</p>
                        <p className="mt-1 text-[11px] text-slate-400">
                          Expires: {formatStaffTimestamp(inv.expires_at)}
                          {inv.last_sent_at ? ` · Last sent: ${formatStaffTimestamp(inv.last_sent_at)}` : ''}
                          {inv.accepted_at ? ` · Accepted: ${formatStaffTimestamp(inv.accepted_at)}` : ''}
                        </p>
                      </div>

                      {isPending && (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            className={secondary}
                            disabled={!canActOnInvite || resendInFlightId === inv.id}
                            onClick={() => void handleResendInvitation(inv)}
                          >
                            {resendInFlightId === inv.id ? 'Resending...' : 'Resend'}
                          </button>
                          <button
                            type="button"
                            className={danger}
                            disabled={!canActOnInvite || revokeInFlightId === inv.id}
                            onClick={() => {
                              setRevokeConfirmTarget(inv);
                              setStaffActionError(null);
                              setModal('api_invite_revoke');
                            }}
                          >
                            {revokeInFlightId === inv.id ? 'Cancelling...' : 'Cancel'}
                          </button>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          <section className="space-y-4 rounded-xl border border-slate-200/90 bg-white p-6 shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-4">
              <div>
                <h2 className="text-base font-bold tracking-tight text-slate-900">Roles &amp; Permissions</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Access control definitions enforced across workspace navigation and actions.
                </p>
              </div>
              <Badge tone="blue">Active Role: {role}</Badge>
            </div>

            <div className="grid gap-3 md:grid-cols-3">
              {[
                {
                  title: 'Admin / Owner',
                  tone: 'green' as const,
                  summary: 'Full administrative, financial, inventory, archive, and settings control.',
                  perms: [
                    'All 15 workspace modules accessible',
                    'Register & edit spare parts, suppliers, customers',
                    'Process full returns & settle account balances',
                    'Archive completed six-month periods & manage staff',
                  ],
                },
                {
                  title: 'Billing Staff',
                  tone: 'amber' as const,
                  summary: 'Counter POS billing, customer lookup, and invoice viewing.',
                  perms: [
                    'Access POS, Products, Compatibility, Customers, Invoices, Returns',
                    'Register new customers & open customer ledgers',
                    'Cannot edit catalogue, adjust stock, or process returns',
                    'No access to Purchases, Suppliers, Reports, or Settings',
                  ],
                },
                {
                  title: 'Viewer',
                  tone: 'slate' as const,
                  summary: 'Read-only monitoring across catalogue, inventory, and analytics.',
                  perms: [
                    'Access Dashboard, Products, Inventory, Compatibility, Reports',
                    'View part technical details & archived snapshots',
                    'Cannot create sales, edit records, or adjust stock',
                    'Cannot create archives or modify system settings',
                  ],
                },
              ].map(item => (
                <div key={item.title} className="rounded-xl border border-slate-200/90 bg-slate-50/60 p-4">
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="text-sm font-bold text-slate-900">{item.title}</h3>
                    <Badge tone={item.tone}>{item.title === role ? 'Current' : 'Defined'}</Badge>
                  </div>
                  <p className="mt-1.5 text-xs text-slate-600">{item.summary}</p>
                  <ul className="mt-3 space-y-1.5 text-[11px] text-slate-600">
                    {item.perms.map(p => (
                      <li key={p} className="flex items-start gap-1.5">
                        <span className="mt-1 h-1.5 w-1.5 shrink-0 rounded-full bg-blue-600" />
                        <span>{p}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ))}
            </div>
          </section>
        </div>
      );
    }

    const settingsCategories = [
      { id: 'business', label: 'Business Profile' },
      { id: 'preferences', label: 'Application Preferences' },
      { id: 'inventory', label: 'Inventory Settings' },
      { id: 'data', label: 'Data Management' },
    ] as const;

    const trimmedShop = shopForm.name.trim();
    const isShopDirty = Boolean(
      shopProfile &&
        (trimmedShop !== shopProfile.name ||
          shopForm.gstin.trim() !== (shopProfile.gstin ?? '') ||
          shopForm.phone.trim() !== (shopProfile.phone ?? '') ||
          shopForm.address.trim() !== (shopProfile.address ?? '') ||
          (canEditBillingDiscountLimit &&
            Number(shopForm.maxBillingStaffDiscountPercent) !==
              (shopProfile.max_billing_staff_discount_percent ?? 15)))
    );
    const totalStorageBytes = (() => {
      try {
        return new Blob([JSON.stringify(store)]).size;
      } catch {
        return 0;
      }
    })();

    return (
      <div className="space-y-4">
        {/* Settings Category Navigation */}
        <div className="flex flex-wrap items-center gap-1.5 rounded-xl border border-slate-200/90 bg-white p-1.5 shadow-2xs">
          {settingsCategories.map(cat => {
            const active = settingsTab === cat.id;
            return (
              <button
                key={cat.id}
                type="button"
                aria-pressed={active}
                onClick={() => setSettingsTab(cat.id)}
                className={`min-h-9 rounded-lg px-3 text-xs font-semibold transition cursor-pointer ${
                  active ? 'bg-blue-600 text-white shadow-2xs' : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                }`}
              >
                {cat.label}
              </button>
            );
          })}
        </div>

        {/* A. Business Profile */}
        {settingsTab === 'business' && (
          <section className="rounded-xl border border-slate-200/90 bg-white p-6 shadow-2xs">
            <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-4">
              <div>
                <h2 className="text-base font-bold tracking-tight text-slate-900">Business Profile</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  Configure store identity displayed across invoices, reports, and sidebar branding.
                </p>
              </div>
              {shopLoading ? (
                <Badge tone="blue">Loading...</Badge>
              ) : isShopDirty ? (
                <Badge tone="amber">Unsaved changes</Badge>
              ) : (
                <Badge tone="green">Saved</Badge>
              )}
            </div>

            {shopError && (
              <div role="alert" className="mt-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                <span>{shopError}</span>
                <button
                  type="button"
                  onClick={() => void loadShopProfile()}
                  className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                >
                  Retry
                </button>
              </div>
            )}

            <form
              className="mt-5 max-w-xl space-y-4"
              onSubmit={async e => {
                e.preventDefault();
                if (!admin || shopSaving) return;
                const validationErr = validateShopProfileForm({
                  ...shopForm,
                  maxBillingStaffDiscountPercent: canEditBillingDiscountLimit
                    ? shopForm.maxBillingStaffDiscountPercent
                    : undefined,
                });
                if (validationErr) {
                  setShopError(validationErr);
                  return;
                }
                setShopError(null);
                setShopSaving(true);
                try {
                  const res = await shopApi.updateProfile({
                    name: shopForm.name.trim(),
                    gstin: shopForm.gstin.trim() || null,
                    phone: shopForm.phone.trim() || null,
                    address: shopForm.address.trim() || null,
                    ...(canEditBillingDiscountLimit
                      ? {
                          max_billing_staff_discount_percent: Number(
                            shopForm.maxBillingStaffDiscountPercent
                          ),
                        }
                      : {}),
                  });
                  setShopProfile(res.shop);
                  setShopForm({
                    name: res.shop.name,
                    gstin: res.shop.gstin ?? '',
                    phone: res.shop.phone ?? '',
                    address: res.shop.address ?? '',
                    maxBillingStaffDiscountPercent: String(res.shop.max_billing_staff_discount_percent ?? 15),
                  });
                  notify('Business profile saved.');
                } catch (err) {
                  setShopError(formatAuthError(err, 'Unable to update shop profile.'));
                } finally {
                  setShopSaving(false);
                }
              }}
            >
              <Field label="Store Brand Name *">
                <input
                  required
                  readOnly={!admin}
                  disabled={shopLoading || shopSaving}
                  aria-label="Store Brand Name"
                  className={`${input} ${!admin ? 'bg-slate-50 text-slate-600' : ''}`}
                  placeholder="e.g. AutoParts Pro"
                  value={shopForm.name}
                  onChange={e => setShopForm(f => ({ ...f, name: e.target.value }))}
                />
              </Field>

              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="GSTIN">
                  <input
                    readOnly={!admin}
                    disabled={shopLoading || shopSaving}
                    aria-label="Shop GSTIN"
                    className={`${input} ${!admin ? 'bg-slate-50 text-slate-600' : ''}`}
                    placeholder="29AAACS1234A1Z1"
                    value={shopForm.gstin}
                    onChange={e => setShopForm(f => ({ ...f, gstin: e.target.value }))}
                  />
                </Field>
                <Field label="Phone">
                  <input
                    readOnly={!admin}
                    disabled={shopLoading || shopSaving}
                    aria-label="Shop Phone"
                    className={`${input} ${!admin ? 'bg-slate-50 text-slate-600' : ''}`}
                    placeholder="9876543210"
                    value={shopForm.phone}
                    onChange={e => setShopForm(f => ({ ...f, phone: e.target.value }))}
                  />
                </Field>
              </div>

              <Field label="Address">
                <input
                  readOnly={!admin}
                  disabled={shopLoading || shopSaving}
                  aria-label="Shop Address"
                  className={`${input} ${!admin ? 'bg-slate-50 text-slate-600' : ''}`}
                  placeholder="Workshop street address"
                  value={shopForm.address}
                  onChange={e => setShopForm(f => ({ ...f, address: e.target.value }))}
                />
              </Field>

              <Field label="Maximum Billing Staff Discount (%)">
                <div className="space-y-1">
                  <input
                    type="number"
                    min="0"
                    max="100"
                    step="0.01"
                    required
                    readOnly={!canEditBillingDiscountLimit}
                    disabled={shopLoading || shopSaving}
                    aria-label="Maximum Billing Staff Discount (%)"
                    className={`${input} font-mono ${!canEditBillingDiscountLimit ? 'bg-slate-50 text-slate-600' : ''}`}
                    value={shopForm.maxBillingStaffDiscountPercent}
                    onChange={e =>
                      setShopForm(f => ({ ...f, maxBillingStaffDiscountPercent: e.target.value }))
                    }
                  />
                  <p className="text-[11px] text-slate-500">
                    Current limit for Billing Staff on POS invoices:{' '}
                    <span className="font-mono font-semibold text-slate-700">
                      {configuredBillingDiscountLimit}%
                    </span>{' '}
                    · Managed by Admin / Owner
                  </p>
                </div>
              </Field>

              <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3.5 text-xs text-slate-600">
                <p className="font-semibold text-slate-800">Receipt &amp; Report Header Preview</p>
                <p className="mt-1 font-bold text-blue-700">{trimmedShop || 'Store Name Required'}</p>
              </div>

              {admin ? (
                <div className="flex flex-wrap items-center gap-2 pt-1">
                  <button
                    className={primary}
                    type="submit"
                    disabled={shopLoading || shopSaving || !trimmedShop || !isShopDirty}
                  >
                    {shopSaving ? 'Saving...' : 'Save Changes'}
                  </button>
                  <button
                    className={secondary}
                    type="button"
                    disabled={shopSaving || !isShopDirty}
                    onClick={() => {
                      setShopError(null);
                      if (shopProfile) {
                        setShopForm({
                          name: shopProfile.name,
                          gstin: shopProfile.gstin ?? '',
                          phone: shopProfile.phone ?? '',
                          address: shopProfile.address ?? '',
                          maxBillingStaffDiscountPercent: String(
                            shopProfile.max_billing_staff_discount_percent ?? 15
                          ),
                        });
                      }
                    }}
                  >
                    Cancel
                  </button>
                </div>
              ) : (
                <p className="text-xs text-slate-500">Only Shop Owners and Admins can edit shop profile details.</p>
              )}
            </form>
          </section>
        )}

        {/* B. Application Preferences */}
        {settingsTab === 'preferences' && (
          <section className="rounded-xl border border-slate-200/90 bg-white p-6 shadow-2xs">
            <div className="border-b border-slate-100 pb-4">
              <h2 className="text-base font-bold tracking-tight text-slate-900">Application Preferences</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Read-only regional currency, taxation, and formatting configuration.
              </p>
            </div>

            <div className="mt-5 grid max-w-2xl gap-4 sm:grid-cols-2">
              <Field label="Operating Currency">
                <input className={`${input} bg-slate-50 text-slate-600`} readOnly value="INR — Indian Rupee (₹)" />
              </Field>
              <Field label="GST Rate">
                <input className={`${input} bg-slate-50 text-slate-600`} readOnly value="18% Standard GST" />
              </Field>
              <Field label="Date & Number Locale">
                <input className={`${input} bg-slate-50 text-slate-600`} readOnly value="en-IN (DD MMM YYYY)" />
              </Field>
              <Field label="Storage Persistence">
                <input className={`${input} bg-slate-50 text-slate-600`} readOnly value="Backend API (MySQL 8)" />
              </Field>
            </div>
          </section>
        )}

        {/* E. Inventory Settings */}
        {settingsTab === 'inventory' && (
          <section className="rounded-xl border border-slate-200/90 bg-white shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-6 py-4">
              <div>
                <h2 className="text-base font-bold tracking-tight text-slate-900">Inventory Settings</h2>
                <p className="mt-0.5 text-xs text-slate-500">
                  {apiInventorySummary
                    ? `Configured per-product minimum stock alert thresholds (${apiInventorySummary.low_stock_count} low · ${apiInventorySummary.out_of_stock_count} out of stock).`
                    : 'Configured per-product minimum stock alert thresholds from backend inventory.'}
                </p>
              </div>
              <div className="flex gap-2">
                <button type="button" className={secondary} onClick={() => navigate('Products')}>
                  Edit in Products
                </button>
                <button type="button" className={secondary} onClick={() => navigate('Inventory')}>
                  Open Inventory
                </button>
              </div>
            </div>

            {apiInventoryError && (
              <div className="flex items-center justify-between gap-3 border-b border-red-100 bg-red-50 px-6 py-3 text-xs text-red-700">
                <span>{apiInventoryError}</span>
                <button
                  type="button"
                  onClick={() => void loadApiInventory()}
                  className="rounded-lg border border-red-200 bg-white px-2.5 py-1 font-semibold text-red-700 hover:bg-red-100"
                >
                  Retry
                </button>
              </div>
            )}

            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="border-b border-slate-100 bg-slate-50/90 text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  <tr>
                    <th className="px-5 py-3">Spare Part</th>
                    <th className="px-5 py-3">SKU</th>
                    <th className="px-5 py-3">Rack</th>
                    <th className="px-5 py-3 text-right">Current Stock</th>
                    <th className="px-5 py-3 text-right">Min Threshold</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {apiInventoryLoading ? (
                    <tr>
                      <td colSpan={5} className="px-5 py-8 text-center text-slate-500">
                        Loading inventory thresholds...
                      </td>
                    </tr>
                  ) : apiInventory.length ? (
                    apiInventory.map(p => (
                      <tr key={p.id} className="hover:bg-slate-50/60">
                        <td className="px-5 py-3 font-semibold text-slate-900">{p.name}</td>
                        <td className="px-5 py-3 font-mono text-slate-600">{p.sku}</td>
                        <td className="px-5 py-3 font-mono text-slate-600">{p.rack}</td>
                        <td className="px-5 py-3 text-right font-mono font-semibold text-slate-800 tabular-nums">
                          {p.stock}
                        </td>
                        <td className="px-5 py-3 text-right font-mono font-bold text-blue-700 tabular-nums">
                          {p.minimum}
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={5} className="px-5 py-8 text-center text-slate-500">
                        No inventory items found for this shop.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {/* F. Data Management */}
        {settingsTab === 'data' && (
          <section className="rounded-xl border border-slate-200/90 bg-white p-6 shadow-2xs space-y-5">
            <div className="border-b border-slate-100 pb-4">
              <h2 className="text-base font-bold tracking-tight text-slate-900">Data Management</h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Server-backed business exports and six-month archive backups for {activeShopName}.
              </p>
            </div>

            <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-4 text-xs text-slate-600">
              All active business records (products, invoices, purchases, customers, suppliers, stock movements, and
              archives) are stored on the backend database isolated to <span className="font-semibold text-slate-900">{activeShopName}</span>.
            </div>

            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              <button
                type="button"
                className={primary}
                disabled={productsCsvExporting}
                onClick={() => void exportProductsCsvFromApi(`inventory_snapshot_${toLocalDateInput()}`)}
              >
                <Icon name="download" className="h-4 w-4" />
                {productsCsvExporting ? 'Exporting...' : 'Export Products CSV'}
              </button>

              <button
                type="button"
                className={secondary}
                onClick={() => {
                  setReport('Archived periods');
                  navigate('Reports');
                }}
              >
                Open Archive Management
              </button>
            </div>
          </section>
        )}
      </div>
    );
  }

  const pageAction = () => {
    if (['Dashboard', 'Invoices'].includes(page) && canBill)
      return (
        <button className={primary} onClick={() => navigate('Billing / POS')}>
          <Icon name="plus" />
          New Sale
        </button>
      );
    if (page === 'Products' && admin)
      return (
        <button
          className={primary}
          onClick={() => {
            setDraft({ ...blankProduct });
            setProductFormError(null);
            setModal('product');
          }}
        >
          <Icon name="plus" />
          Add Part
        </button>
      );
    if (page === 'Inventory' && admin)
      return (
        <button
          className={primary}
          onClick={() => {
            setAdjustError(null);
            setAdjustReason('Manual Inventory Adjustment');
            setFound(apiInventory[0] || null);
            setQty(1);
            setModal('adjust');
          }}
        >
          <Icon name="plus" />
          Stock Adjustment
        </button>
      );
    if ((page === 'Customers' || page === 'Suppliers') && (admin || (page === 'Customers' && canBill)))
      return (
        <button
          className={primary}
          onClick={() => {
            setContactFormError(null);
            setContact({ id: '', name: '', phone: '', email: '', address: '', gst: '', balance: 0 });
            setModal('contact');
          }}
        >
          <Icon name="plus" />
          New {page === 'Customers' ? 'Customer' : 'Supplier'}
        </button>
      );
    if (page === 'Purchases' && admin)
      return (
        <button
          className={primary}
          onClick={() => {
            void openPurchaseModal();
          }}
        >
          <Icon name="plus" />
          Record Purchase
        </button>
      );
    if (page === 'Team & Roles' && admin)
      return (
        <button
          className={primary}
          onClick={openInviteModal}
        >
          <Icon name="plus" />
          Invite Team Member
        </button>
      );

    if (
      [
        'Billing / POS',
        'Barcode Stock Manager',
        'Vehicle Compatibility',
        'Returns',
        'Reports',
        'Activity Logs',
        'Settings',
      ].includes(page)
    )
      return null;

    return (
      <button
        className={secondary}
        disabled={productsCsvExporting}
        onClick={() => void exportProductsCsvFromApi(page)}
      >
        <Icon name="download" />
        {productsCsvExporting ? 'Exporting...' : 'Export CSV'}
      </button>
    );
  };

  return (
    <div className="min-h-screen overflow-x-hidden bg-slate-50 font-sans text-slate-800 selection:bg-blue-100">
      {/* Mobile Backdrop */}
      {mobileNav && (
        <button
          className="fixed inset-0 z-40 bg-slate-950/60 backdrop-blur-xs lg:hidden"
          aria-label="Close navigation"
          onClick={() => setMobileNav(false)}
        />
      )}

      {/* Sidebar Navigation */}
      <aside
        className={`fixed inset-y-0 left-0 z-50 flex w-[244px] flex-col border-r border-slate-800/80 bg-[#0B1324] text-slate-300 transition-transform duration-200 ease-out print:hidden lg:translate-x-0 ${
          mobileNav ? 'translate-x-0 shadow-2xl' : '-translate-x-full'
        }`}
      >
        <div className="flex h-15 shrink-0 items-center gap-2.5 border-b border-slate-800/90 px-4">
          <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-600 text-white shadow-xs">
            <Icon name="wrench" className="h-4 w-4" />
          </span>
          <div className="min-w-0">
            <p className="text-[15px] font-bold tracking-tight text-white leading-tight">
              AutoParts<span className="text-blue-400">Pro</span>
            </p>
            <p className="truncate text-[11px] font-medium text-slate-400">Inventory &amp; Spares POS</p>
          </div>
        </div>

        {/* Store badge */}
        <div className="mx-3 mb-2 mt-3 flex items-center gap-2.5 rounded-lg border border-slate-800 bg-slate-800/60 px-3 py-2">
          <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md bg-blue-600 text-[11px] font-bold text-white">
            {activeShopName.slice(0, 2).toUpperCase()}
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-xs font-semibold text-white leading-tight">{activeShopName}</p>
          </div>
        </div>

        <nav aria-label="Main navigation" className="min-h-0 flex-1 overflow-y-auto px-2.5 py-1 space-y-0.5">
          <p className="px-2.5 pt-1.5 pb-1 text-[10px] font-bold uppercase tracking-wider text-slate-500">
            Operations
          </p>
          {allowed.map(([name, icon], i) => (
            <div key={name}>
              {name === 'Team & Roles' && (
                <p className="mt-2.5 border-t border-slate-800/80 px-2.5 pt-2.5 pb-1 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  Administration
                </p>
              )}
              <button
                aria-label={name}
                aria-current={page === name ? 'page' : undefined}
                onClick={() => navigate(name)}
                className={`flex min-h-[34px] w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-[12.5px] font-medium transition-colors cursor-pointer ${
                  page === name
                    ? 'bg-blue-600 text-white font-semibold shadow-2xs'
                    : 'text-slate-300 hover:bg-slate-800/75 hover:text-white'
                }`}
              >
                <Icon name={icon} className="h-4 w-4 shrink-0" />
                <span className="flex-1 truncate">{name}</span>
                {i === 4 && (low.length + empty.length > 0) && (
                  <span className="rounded-full bg-amber-500/20 px-1.5 py-0.5 text-[10px] font-bold text-amber-400">
                    {low.length + empty.length}
                  </span>
                )}
              </button>
            </div>
          ))}
        </nav>

        {/* Quick Help Link */}
        <div className="border-t border-slate-800/90 p-2.5">
          <button
            className="flex w-full items-center gap-2 rounded-lg bg-slate-800/60 px-2.5 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800 hover:text-white transition cursor-pointer"
            onClick={() => setModal('help')}
          >
            <Icon name="help" className="h-4 w-4 text-blue-400" />
            <span>Guide &amp; Hotkeys</span>
          </button>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="min-w-0 lg:ml-[244px]">
        {/* Top Navbar */}
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-slate-200/90 bg-white/95 px-4 backdrop-blur-sm print:hidden md:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              className="flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200 text-slate-600 hover:bg-slate-50 lg:hidden cursor-pointer"
              aria-label="Open navigation drawer"
              onClick={() => setMobileNav(true)}
            >
              <Icon name="layers" className="h-4.5 w-4.5" />
            </button>
            <div className="hidden items-center gap-2 text-xs font-medium text-slate-500 md:flex">
              <span className="font-semibold text-slate-700">{activeShopName}</span>
              <Icon name="chevron" className="h-3 w-3 text-slate-400" />
              <span className="font-semibold text-slate-900">{page}</span>
            </div>
          </div>

          <div className="flex items-center gap-3">
            {/* Low stock alert badge button */}
            <button
              className="relative flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200/90 bg-white text-slate-600 hover:bg-slate-50 hover:text-slate-900 shadow-2xs cursor-pointer"
              aria-label="Stock Alert Notification"
              onClick={() => {
                setPage('Inventory');
                setStockFilter('Low stock');
              }}
            >
              <Icon name="bell" className="h-4 w-4" />
              {low.length + empty.length > 0 && (
                <span className="absolute -top-1 -right-1 flex h-4 w-4 items-center justify-center rounded-full bg-red-600 text-[9px] font-bold text-white ring-2 ring-white">
                  {low.length + empty.length}
                </span>
              )}
            </button>

            <span className="h-6 w-px bg-slate-200" />

            {/* Authenticated Account Menu */}
            <ProfileMenu />
          </div>
        </header>

        {/* View Page Wrapper */}
        <main className="mx-auto max-w-[1720px] px-4 py-4 md:px-6 md:py-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-2.5">
                <h1 className="text-xl font-extrabold tracking-tight text-slate-900 sm:text-2xl">
                  {page === 'Dashboard' ? 'Executive Dashboard' : page}
                </h1>
              </div>
              <p className="mt-0.5 text-xs font-medium text-slate-500">
                {descriptions[page] || `Manage your ${page.toLowerCase()} effortlessly.`}
              </p>
            </div>

            <div className="flex gap-2">
              {page === 'Dashboard' && (
                <button
                  className={`${secondary} hidden min-h-9 rounded-lg px-3.5 text-xs sm:inline-flex`}
                  disabled={apiExportingType !== null}
                  onClick={() => {
                    void handleReportCsvExport(resolveDashboardExportType(role));
                  }}
                >
                  <Icon name="download" className="h-3.5 w-3.5" />
                  {apiExportingType ? 'Exporting...' : 'Export Report'}
                </button>
              )}
              {pageAction()}
            </div>
          </div>

          {renderPage()}

          <footer className="mt-12 flex flex-wrap items-center justify-between gap-4 border-t border-slate-200/90 pt-6 text-xs text-slate-500">
            <span>© {new Date().getFullYear()} AutoParts Pro · Engineered for Automobile Spares Retailers</span>
            <span className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full bg-emerald-500" />
              Offline Ready · Fast Indexing
            </span>
          </footer>
        </main>
      </div>

      {/* Toast popup */}
      {toast && (
        <div
          role="status"
          className="fixed bottom-6 right-6 z-[60] flex max-w-[calc(100vw-3rem)] items-center gap-3 rounded-2xl bg-slate-900 px-5 py-3.5 text-xs font-bold text-white shadow-2xl ring-1 ring-white/10"
        >
          <Icon name="check" className="h-4 w-4 text-emerald-400" />
          <span>{toast}</span>
          <button
            aria-label="Dismiss notification"
            className="ml-2 text-slate-400 hover:text-white"
            onClick={() => setToast('')}
          >
            ✕
          </button>
        </div>
      )}

      {/* Global Modals */}
      {modal && (
        <Modal
          title={
            {
              product: draft.id ? 'Edit Spare Part' : 'Register New Spare Part',
              invoice: 'Tax Invoice Receipt',
              return_details: selectedInvoice?.returned
                ? 'Return Summary & Stock Log'
                : 'Review & Confirm Full Return',
              camera: 'Barcode Camera Lens',
              contact: `${contact.id ? 'Edit' : 'Register'} ${page === 'Suppliers' ? 'Supplier' : 'Customer'}`,
              supplier_details: 'Supplier Account Details',
              ledger: `${contact.name} · Account Ledger`,
              purchase: 'Record Inward Stock Shipment',
              purchase_details: 'Purchase Shipment Details',
              pos_invoice_created: 'Invoice Created',
              api_invoice: 'Invoice Details',
              api_return_details: 'Return Details',
              adjust: 'Manual Inventory Adjustment',
              staff: 'Invite Team Member',
              api_staff_details: 'Team Member Details',
              api_staff_confirm:
                staffEditMode === 'role' ? 'Confirm Role Change' : 'Confirm Membership Status Change',
              api_invite_revoke: 'Cancel Pending Invitation',
              help: 'AutoParts Pro Quick Reference',
              details: 'Part Technical Specification',
              archive: 'Review & Confirm Six-Month Archive',
              archive_view: 'Archived Six-Month Period Snapshot',
              activity_details: 'Activity Record Details',
              api_archive_create: 'Review & Confirm Six-Month Archive',
              api_archive_view: 'Archived Six-Month Period Snapshot',
              api_activity_details: 'Activity Log Details',
            }[modal] || modal
          }
          close={() => setModal(null)}
        >
          {modal === 'product' && (() => {
            const textLabels: Record<
              'name' | 'sku' | 'barcode' | 'brand' | 'category' | 'manufacturer' | 'model' | 'year' | 'variant' | 'part' | 'rack',
              string
            > = {
              name: 'Product Name',
              sku: 'SKU Code',
              barcode: 'Barcode / EAN',
              brand: 'Manufacturer Brand',
              category: 'Part Category',
              manufacturer: 'Vehicle Make',
              model: 'Vehicle Model',
              year: 'Year Compatibility',
              variant: 'Engine / Variant',
              part: 'OEM Part Number',
              rack: 'Rack Location Bin',
            };
            const numberLabels: Record<'cost' | 'price' | 'stock' | 'minimum', string> = {
              cost: 'Purchase Unit Cost (₹)',
              price: 'Retail Selling Price (₹)',
              stock: 'Opening Stock Quantity',
              minimum: 'Low-Stock Alert Level',
            };
            const renderTextField = (k: keyof typeof textLabels) => (
              <Field key={k} label={textLabels[k]}>
                <input
                  className={input}
                  required={['name', 'sku', 'barcode', 'brand'].includes(k)}
                  value={draft[k]}
                  onChange={e => setDraft({ ...draft, [k]: e.target.value })}
                />
              </Field>
            );
            const isEditingProduct = Boolean(draft.id);
            const renderNumberField = (k: keyof typeof numberLabels) => (
              <Field key={k} label={numberLabels[k]}>
                <input
                  className={`${input} ${k === 'stock' && isEditingProduct ? 'bg-slate-50 text-slate-500' : ''}`}
                  required={!(k === 'stock' && isEditingProduct)}
                  disabled={productSubmitting || (k === 'stock' && isEditingProduct)}
                  type="number"
                  min="0"
                  step={k === 'cost' || k === 'price' ? '0.01' : '1'}
                  value={draft[k]}
                  onChange={e => setDraft({ ...draft, [k]: Number(e.target.value) })}
                />
              </Field>
            );
            const visibleNumberKeys = (
              admin ? (['cost', 'price', 'stock', 'minimum'] as const) : (['price', 'stock', 'minimum'] as const)
            );
            return (
              <form onSubmit={saveProduct} className="space-y-5">
                {productFormError && (
                  <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                    {productFormError}
                  </div>
                )}
                <div className="space-y-3">
                  <h3 className="border-b border-slate-100 pb-1.5 text-xs font-bold uppercase tracking-wider text-slate-500">
                    Basic Product Information
                  </h3>
                  <div className="grid gap-4 md:grid-cols-2">
                    {(['name', 'sku', 'brand', 'category'] as const).map(renderTextField)}
                  </div>
                </div>

                <div className="space-y-3">
                  <h3 className="border-b border-slate-100 pb-1.5 text-xs font-bold uppercase tracking-wider text-slate-500">
                    Pricing &amp; Stock
                  </h3>
                  <div className="grid gap-4 md:grid-cols-2">
                    {visibleNumberKeys.map(renderNumberField)}
                  </div>
                </div>

                <div className="space-y-3">
                  <h3 className="border-b border-slate-100 pb-1.5 text-xs font-bold uppercase tracking-wider text-slate-500">
                    Vehicle Compatibility
                  </h3>
                  <div className="grid gap-4 md:grid-cols-2">
                    {(['manufacturer', 'model', 'year', 'variant', 'part'] as const).map(renderTextField)}
                  </div>
                </div>

                <div className="space-y-3">
                  <h3 className="border-b border-slate-100 pb-1.5 text-xs font-bold uppercase tracking-wider text-slate-500">
                    Storage &amp; Additional Details
                  </h3>
                  <div className="grid gap-4 md:grid-cols-2">
                    {(['barcode', 'rack'] as const).map(renderTextField)}
                  </div>
                  <Field label="Description & Technical Fitment Notes">
                    <textarea
                      className={`${input} py-2.5 h-20 resize-none`}
                      value={draft.description}
                      onChange={e => setDraft({ ...draft, description: e.target.value })}
                    />
                  </Field>
                </div>

                <div className="flex flex-wrap justify-between gap-3 pt-2 border-t border-slate-100">
                  {draft.id && (
                    <button
                      type="button"
                      disabled={productSubmitting}
                      className={danger}
                      onClick={() => void deactivateApiProduct(Number(draft.id))}
                    >
                      {productSubmitting ? 'Processing...' : 'Deactivate Part'}
                    </button>
                  )}
                  <button className={`${primary} ml-auto`} type="submit" disabled={productSubmitting}>
                    {productSubmitting ? 'Saving...' : 'Save Part to Catalogue'}
                  </button>
                </div>
              </form>
            );
          })()}

          {modal === 'pos_invoice_created' && lastCreatedInvoice && (
            <div className="space-y-4 text-xs">
              <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-4">
                <div>
                  <h3 className="text-lg font-extrabold tracking-tight text-blue-700">{activeShopName}</h3>
                  <p className="mt-0.5 font-mono text-xs text-slate-500">
                    Invoice #{lastCreatedInvoice.invoiceNumber} ·{' '}
                    {lastCreatedInvoice.issuedAt ? dateLabel(lastCreatedInvoice.issuedAt) : 'Issued'}
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Badge tone="slate">{lastCreatedInvoice.paymentMethod}</Badge>
                  <Badge
                    tone={
                      lastCreatedInvoice.paymentStatus === 'paid'
                        ? 'green'
                        : lastCreatedInvoice.paymentStatus === 'partial'
                        ? 'amber'
                        : 'red'
                    }
                  >
                    {lastCreatedInvoice.paymentStatus.toUpperCase()}
                  </Badge>
                  <Badge tone="slate">Return: {lastCreatedInvoice.returnStatus}</Badge>
                </div>
              </div>

              <div className="rounded-xl border border-slate-200/80 bg-slate-50/80 p-3.5">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Customer</p>
                <p className="mt-0.5 text-sm font-bold text-slate-900">{lastCreatedInvoice.customerName}</p>
                {lastCreatedInvoice.customerPhone && (
                  <p className="mt-0.5 font-mono text-slate-600">{lastCreatedInvoice.customerPhone}</p>
                )}
              </div>

              <div className="overflow-hidden rounded-xl border border-slate-200/90">
                <div className="border-b border-slate-100 bg-slate-50 px-3.5 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  Purchased Items ({lastCreatedInvoice.items.length})
                </div>
                <div className="max-h-56 divide-y divide-slate-100 overflow-y-auto bg-white px-3.5">
                  {lastCreatedInvoice.items.map(item => (
                    <div key={item.id} className="flex items-center justify-between gap-3 py-3">
                      <div className="min-w-0">
                        <p className="font-semibold text-slate-900">{item.productName}</p>
                        <p className="mt-0.5 font-mono text-[11px] text-slate-500">
                          {item.sku ? `SKU: ${item.sku} · ` : ''}
                          {item.quantity} {item.quantity === 1 ? 'unit' : 'units'} × {money(Number(item.unitPrice))}
                        </p>
                      </div>
                      <strong className="shrink-0 font-mono text-slate-900 tabular-nums">
                        {money(Number(item.lineTotal))}
                      </strong>
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-1.5 rounded-xl border border-slate-200/90 bg-slate-50/50 p-3.5">
                {[
                  ['Subtotal', lastCreatedInvoice.subtotal],
                  ['Discount', `-${lastCreatedInvoice.discountAmount}`],
                  ['GST (18%)', lastCreatedInvoice.taxAmount],
                  ['Grand Total', lastCreatedInvoice.totalAmount],
                  ['Amount Paid', lastCreatedInvoice.paidAmount],
                  ['Balance Due', lastCreatedInvoice.balanceDue],
                ].map(([label, val]) => (
                  <div
                    key={label}
                    className={`flex justify-between font-medium ${
                      label === 'Grand Total' ? 'border-t border-slate-200 pt-1.5 text-slate-900' : 'text-slate-600'
                    }`}
                  >
                    <span>{label}</span>
                    <strong
                      className={`font-mono tabular-nums ${
                        label === 'Grand Total'
                          ? 'text-sm font-bold text-blue-700'
                          : label === 'Balance Due' && Number(val) > 0
                          ? 'text-rose-600'
                          : ''
                      }`}
                    >
                      {money(Number(val))}
                    </strong>
                  </div>
                ))}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className={primary}
                    onClick={() => {
                      if (!printUiInvoice(lastCreatedInvoice, shopProfile ?? activeShopName)) {
                        notify('Please permit pop-ups to print this invoice.');
                      }
                    }}
                  >
                    <Icon name="printer" className="h-4 w-4" />
                    Print / Save PDF
                  </button>
                  <button
                    type="button"
                    className={secondary}
                    onClick={() => void openApiInvoiceDetail(Number(lastCreatedInvoice.id), lastCreatedInvoice)}
                  >
                    View Invoice
                  </button>
                </div>
                <button type="button" className={secondary} onClick={() => setModal(null)}>
                  Done
                </button>
              </div>
            </div>
          )}

          {modal === 'api_invoice' && (() => {
            const alreadyReturnedMap = computeAlreadyReturnedByItem(apiInvoiceReturnsHistory);
            const remainingMap = apiSelectedInvoice
              ? computeRemainingReturnQuantities(apiSelectedInvoice, apiInvoiceReturnsHistory)
              : {};
            const hasRemainingEligible = Object.values(remainingMap).some(q => q > 0);

            return (
            <div className="space-y-4 text-xs">
              {apiInvoiceDetailLoading && (
                <div role="status" className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs font-medium text-slate-600">
                  Loading invoice details...
                </div>
              )}

              {apiInvoiceDetailError && (
                <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
                  <span>{apiInvoiceDetailError}</span>
                  {apiSelectedInvoice && (
                    <button
                      type="button"
                      onClick={() => void openApiInvoiceDetail(Number(apiSelectedInvoice.id), apiSelectedInvoice)}
                      className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                    >
                      Retry
                    </button>
                  )}
                </div>
              )}

              {apiLastCreatedReturn && (
                <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
                  <p className="font-bold">
                    Return #RET-{apiLastCreatedReturn.id} processed ({apiLastCreatedReturn.returnType.toUpperCase()})
                  </p>
                  <p className="mt-0.5">
                    Refund Amount: <strong className="font-mono">{money(Number(apiLastCreatedReturn.refundAmount))}</strong>
                    {Number(apiLastCreatedReturn.balanceAdjusted) > 0 && (
                      <> · Customer Balance Adjusted: <strong className="font-mono">-{money(Number(apiLastCreatedReturn.balanceAdjusted))}</strong></>
                    )}
                  </p>
                </div>
              )}

              {apiSelectedInvoice && (
                <>
                  <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-4">
                    <div>
                      <h3 className="text-lg font-extrabold tracking-tight text-blue-700">{activeShopName}</h3>
                      <p className="mt-0.5 font-mono text-xs text-slate-500">
                        Invoice #{apiSelectedInvoice.invoiceNumber} ·{' '}
                        {apiSelectedInvoice.issuedAt ? dateLabel(apiSelectedInvoice.issuedAt) : 'Issued'}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge tone="slate">{apiSelectedInvoice.paymentMethod}</Badge>
                      <Badge
                        tone={
                          apiSelectedInvoice.paymentStatus === 'paid'
                            ? 'green'
                            : apiSelectedInvoice.paymentStatus === 'partial'
                            ? 'amber'
                            : 'red'
                        }
                      >
                        {apiSelectedInvoice.paymentStatus.toUpperCase()}
                      </Badge>
                      <Badge
                        tone={
                          apiSelectedInvoice.returnStatus === 'full'
                            ? 'red'
                            : apiSelectedInvoice.returnStatus === 'partial'
                            ? 'amber'
                            : 'slate'
                        }
                      >
                        Return: {apiSelectedInvoice.returnStatus}
                      </Badge>
                    </div>
                  </div>

                  <div className="rounded-xl border border-slate-200/80 bg-slate-50/80 p-3.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Customer</p>
                    <p className="mt-0.5 text-sm font-bold text-slate-900">{apiSelectedInvoice.customerName}</p>
                    {apiSelectedInvoice.customerPhone && (
                      <p className="mt-0.5 font-mono text-slate-600">{apiSelectedInvoice.customerPhone}</p>
                    )}
                  </div>

                  <div className="overflow-hidden rounded-xl border border-slate-200/90">
                    <div className="border-b border-slate-100 bg-slate-50 px-3.5 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                      Purchased Items ({apiSelectedInvoice.items.length})
                    </div>
                    <div className="max-h-56 divide-y divide-slate-100 overflow-y-auto bg-white px-3.5">
                      {apiSelectedInvoice.items.map(item => {
                        const prevReturned = alreadyReturnedMap[item.id] ?? 0;
                        const rem = remainingMap[item.id] ?? item.quantity;
                        return (
                          <div key={item.id} className="flex items-center justify-between gap-3 py-3">
                            <div className="min-w-0">
                              <p className="font-semibold text-slate-900">{item.productName}</p>
                              <p className="mt-0.5 font-mono text-[11px] text-slate-500">
                                {item.sku ? `SKU: ${item.sku} · ` : ''}
                                {item.quantity} {item.quantity === 1 ? 'unit' : 'units'} × {money(Number(item.unitPrice))}
                                {prevReturned > 0 && ` · Returned: ${prevReturned} · Eligible: ${rem}`}
                              </p>
                            </div>
                            <strong className="shrink-0 font-mono text-slate-900 tabular-nums">
                              {money(Number(item.lineTotal))}
                            </strong>
                          </div>
                        );
                      })}
                    </div>
                  </div>

                  <div className="space-y-1.5 rounded-xl border border-slate-200/90 bg-slate-50/50 p-3.5">
                    {[
                      ['Subtotal', apiSelectedInvoice.subtotal],
                      ['Discount', `-${apiSelectedInvoice.discountAmount}`],
                      ['GST (18%)', apiSelectedInvoice.taxAmount],
                      ['Grand Total', apiSelectedInvoice.totalAmount],
                      ['Amount Paid', apiSelectedInvoice.paidAmount],
                      ['Balance Due', apiSelectedInvoice.balanceDue],
                    ].map(([label, val]) => (
                      <div
                        key={label}
                        className={`flex justify-between font-medium ${
                          label === 'Grand Total' ? 'border-t border-slate-200 pt-1.5 text-slate-900' : 'text-slate-600'
                        }`}
                      >
                        <span>{label}</span>
                        <strong
                          className={`font-mono tabular-nums ${
                            label === 'Grand Total'
                              ? 'text-sm font-bold text-blue-700'
                              : label === 'Balance Due' && Number(val) > 0
                              ? 'text-rose-600'
                              : ''
                          }`}
                        >
                          {money(Number(val))}
                        </strong>
                      </div>
                    ))}
                  </div>

                  {apiInvoiceReturnsHistory.length > 0 && (
                    <div className="rounded-xl border border-slate-200/90 bg-slate-50/60 p-3.5 space-y-2">
                      <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
                        Previous Returns ({apiInvoiceReturnsHistory.length})
                      </p>
                      <div className="space-y-1.5">
                        {apiInvoiceReturnsHistory.map(r => (
                          <div key={r.id} className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2">
                            <div>
                              <span className="font-mono font-bold text-slate-800">#RET-{r.id}</span> ·{' '}
                              <span className="uppercase font-semibold">{r.returnType}</span> ·{' '}
                              <span className="text-slate-500">{r.returnedAt ? dateLabel(r.returnedAt) : '—'}</span>
                              {r.notes && <p className="text-[11px] text-slate-500">{r.notes}</p>}
                            </div>
                            <strong className="font-mono text-rose-600">-{money(Number(r.refundAmount))}</strong>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {admin && apiReturnFormOpen && apiSelectedInvoice.returnStatus !== 'full' && hasRemainingEligible && (
                    <form
                      noValidate
                      onSubmit={e => void submitApiReturn(e)}
                      className="space-y-3 rounded-xl border border-rose-200 bg-rose-50/40 p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <p className="text-xs font-bold uppercase tracking-wider text-rose-800">
                          Process Return
                        </p>
                        <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5">
                          <button
                            type="button"
                            disabled={apiReturnSubmitting}
                            onClick={() => setApiReturnMode('full')}
                            className={`rounded-md px-2.5 py-1 text-[11px] font-semibold cursor-pointer ${
                              apiReturnMode === 'full' ? 'bg-rose-600 text-white' : 'text-slate-600 hover:text-slate-900'
                            }`}
                          >
                            Full Remaining
                          </button>
                          <button
                            type="button"
                            disabled={apiReturnSubmitting}
                            onClick={() => setApiReturnMode('partial')}
                            className={`rounded-md px-2.5 py-1 text-[11px] font-semibold cursor-pointer ${
                              apiReturnMode === 'partial' ? 'bg-rose-600 text-white' : 'text-slate-600 hover:text-slate-900'
                            }`}
                          >
                            Partial Return
                          </button>
                        </div>
                      </div>

                      {apiReturnMode === 'partial' && (
                        <div className="space-y-2 rounded-lg border border-slate-200 bg-white p-3">
                          <p className="text-[11px] font-semibold text-slate-600">
                            Select quantities to return (eligible items only):
                          </p>
                          {apiSelectedInvoice.items.map(item => {
                            const maxElig = remainingMap[item.id] ?? 0;
                            const prevRet = alreadyReturnedMap[item.id] ?? 0;
                            const val = apiReturnQtyMap[item.id] ?? 0;
                            return (
                              <div key={item.id} className="flex items-center justify-between gap-3 border-b border-slate-100 pb-2 last:border-b-0 last:pb-0">
                                <div className="min-w-0">
                                  <p className="font-semibold text-slate-900">{item.productName}</p>
                                  <p className="text-[11px] text-slate-500 font-mono">
                                    Sold: {item.quantity} · Returned: {prevRet} · Eligible: {maxElig} · {money(Number(item.unitPrice))}
                                  </p>
                                </div>
                                {maxElig > 0 ? (
                                  <input
                                    type="number"
                                    min={0}
                                    max={maxElig}
                                    step={1}
                                    disabled={apiReturnSubmitting}
                                    aria-label={`Return quantity for ${item.productName}`}
                                    value={val}
                                    onChange={e =>
                                      setApiReturnQtyMap(prev => ({
                                        ...prev,
                                        [item.id]: Math.max(0, Math.floor(Number(e.target.value) || 0)),
                                      }))
                                    }
                                    className="h-8 w-20 rounded-lg border border-slate-200 px-2 text-right font-mono text-xs"
                                  />
                                ) : (
                                  <Badge tone="slate">Returned</Badge>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}

                      <label className="flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={apiReturnRestock}
                          disabled={apiReturnSubmitting}
                          onChange={e => setApiReturnRestock(e.target.checked)}
                          className="h-4 w-4 rounded border-slate-300 text-blue-600"
                        />
                        Restock returned items back into inventory
                      </label>

                      <Field label="Return Reason / Notes (Optional)">
                        <input
                          type="text"
                          maxLength={255}
                          disabled={apiReturnSubmitting}
                          className={`${input} min-h-9 rounded-lg px-3 py-1.5 text-xs`}
                          placeholder="e.g., Damaged part, customer cancelled..."
                          value={apiReturnNotes}
                          onChange={e => setApiReturnNotes(e.target.value)}
                        />
                      </Field>

                      {apiReturnError && (
                        <div
                          role="alert"
                          className={`rounded-xl border px-3 py-2 text-xs font-medium ${
                            apiReturnAmbiguousFailure
                              ? 'border-amber-200 bg-amber-50 text-amber-900'
                              : 'border-red-200 bg-red-50 text-red-700'
                          }`}
                        >
                          {apiReturnError}
                        </div>
                      )}

                      <div className="flex flex-wrap justify-end gap-2">
                        <button
                          type="button"
                          disabled={apiReturnSubmitting}
                          className={secondary}
                          onClick={() => {
                            setApiReturnFormOpen(false);
                            setApiReturnError(null);
                            setApiReturnAmbiguousFailure(false);
                          }}
                        >
                          Cancel
                        </button>
                        <button type="submit" disabled={apiReturnSubmitting} className={danger}>
                          {apiReturnSubmitting ? 'Processing Return...' : 'Confirm Return'}
                        </button>
                      </div>
                    </form>
                  )}
                </>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                <div className="flex flex-wrap gap-2">
                  {apiSelectedInvoice && (
                    <button
                      type="button"
                      className={primary}
                      onClick={() => {
                        if (!printUiInvoice(apiSelectedInvoice, shopProfile ?? activeShopName)) {
                          notify('Please permit pop-ups to print this invoice.');
                        }
                      }}
                    >
                      <Icon name="printer" className="h-4 w-4" />
                      Print / Save PDF
                    </button>
                  )}
                  {admin &&
                    apiSelectedInvoice &&
                    apiSelectedInvoice.returnStatus !== 'full' &&
                    hasRemainingEligible &&
                    !apiReturnFormOpen && (
                      <button
                        type="button"
                        className={danger}
                        onClick={() => {
                          setApiReturnError(null);
                          setApiReturnAmbiguousFailure(false);
                          setApiReturnFormOpen(true);
                        }}
                      >
                        Process Return
                      </button>
                    )}
                </div>
                <button type="button" className={secondary} onClick={() => setModal(null)}>
                  Close
                </button>
              </div>
            </div>
            );
          })()}

          {modal === 'api_return_details' && (
            <div className="space-y-4 text-xs">
              {apiReturnDetailLoading && (
                <div role="status" className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-xs font-medium text-slate-600">
                  Loading return details...
                </div>
              )}

              {apiReturnDetailError && (
                <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs font-medium text-red-700">
                  <span>{apiReturnDetailError}</span>
                  {apiSelectedReturn && (
                    <button
                      type="button"
                      onClick={() => void openApiReturnDetails(apiSelectedReturn)}
                      className="rounded-lg border border-red-200 bg-white px-3 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                    >
                      Retry
                    </button>
                  )}
                </div>
              )}

              {apiSelectedReturn && (
                <>
                  <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-100 pb-4">
                    <div>
                      <p className="font-mono text-sm font-bold text-blue-700">#RET-{apiSelectedReturn.id}</p>
                      <p className="mt-0.5 text-slate-500">
                        Invoice #{apiSelectedReturn.invoiceNumber} ·{' '}
                        {apiSelectedReturn.returnedAt ? dateLabel(apiSelectedReturn.returnedAt) : '—'}
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Badge tone={apiSelectedReturn.returnType === 'full' ? 'red' : 'amber'}>
                        {apiSelectedReturn.returnType === 'full' ? 'Full Return' : 'Partial Return'}
                      </Badge>
                      {apiReturnDetailInvoice && (
                        <Badge tone="slate">
                          Payment: {apiReturnDetailInvoice.paymentStatus.toUpperCase()}
                        </Badge>
                      )}
                    </div>
                  </div>

                  <div className="rounded-xl border border-slate-200/80 bg-slate-50/80 p-3.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Customer Snapshot</p>
                    <p className="mt-1 text-sm font-bold text-slate-900">
                      {apiReturnDetailInvoice?.customerName ?? apiSelectedReturn.customerName}
                    </p>
                    {apiReturnDetailInvoice?.customerPhone && (
                      <p className="mt-0.5 font-mono text-slate-600">{apiReturnDetailInvoice.customerPhone}</p>
                    )}
                    {apiSelectedReturn.notes && (
                      <p className="mt-1.5 text-xs text-slate-600">
                        Reason: <span className="font-medium text-slate-800">{apiSelectedReturn.notes}</span>
                      </p>
                    )}
                  </div>

                  <div className="overflow-hidden rounded-xl border border-slate-200/90">
                    <div className="border-b border-slate-100 bg-slate-50 px-3.5 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                      Returned Items ({apiSelectedReturn.items.length})
                    </div>
                    <div className="max-h-52 divide-y divide-slate-100 overflow-y-auto bg-white px-3.5">
                      {apiSelectedReturn.items.map(retItem => {
                        const invItem = apiReturnDetailInvoice?.items.find(i => i.id === retItem.invoiceItemId);
                        return (
                          <div key={retItem.id} className="flex items-center justify-between gap-3 py-2.5">
                            <div className="min-w-0">
                              <p className="font-semibold text-slate-900">
                                {invItem?.productName ?? `Product #${retItem.productId}`}
                              </p>
                              <p className="font-mono text-[11px] text-slate-500">
                                {invItem?.sku ? `SKU: ${invItem.sku} · ` : ''}
                                {retItem.quantity} {retItem.quantity === 1 ? 'unit' : 'units'}
                                {invItem ? ` × ${money(Number(invItem.unitPrice))}` : ''}
                              </p>
                            </div>
                            <strong className="font-mono text-rose-600 tabular-nums">
                              -{money(Number(retItem.refundAmount))}
                            </strong>
                          </div>
                        );
                      })}
                    </div>
                  </div>

                  <div className="space-y-1.5 rounded-xl border border-slate-200/90 bg-slate-50/50 p-3.5">
                    <div className="flex justify-between font-medium text-slate-700">
                      <span>Total Refund Amount</span>
                      <strong className="font-mono text-sm font-bold text-rose-600 tabular-nums">
                        {money(Number(apiSelectedReturn.refundAmount))}
                      </strong>
                    </div>
                    <div className="flex justify-between font-medium text-slate-600">
                      <span>Customer Balance Adjusted</span>
                      <strong className="font-mono tabular-nums">
                        {money(Number(apiSelectedReturn.balanceAdjusted))}
                      </strong>
                    </div>
                  </div>
                </>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                <div className="flex flex-wrap gap-2">
                  {apiSelectedReturn && (
                    <button
                      type="button"
                      className={secondary}
                      onClick={() => void openApiInvoiceDetail(Number(apiSelectedReturn.invoiceId), apiReturnDetailInvoice)}
                    >
                      View Original Invoice
                    </button>
                  )}
                  {admin && apiSelectedReturn && apiReturnDetailInvoice && apiReturnDetailInvoice.returnStatus !== 'full' && (
                    <button
                      type="button"
                      className={danger}
                      onClick={() => void openApiInvoiceDetail(Number(apiSelectedReturn.invoiceId), apiReturnDetailInvoice, true)}
                    >
                      Process Another Return
                    </button>
                  )}
                </div>
                <button type="button" className={secondary} onClick={() => setModal(null)}>
                  Close
                </button>
              </div>
            </div>
          )}

          {modal === 'camera' && (
            <CameraBarcodeScanner
              onScan={(scannedCode: string) => {
                setModal(null);
                handleScan(scannedCode);
              }}
              onClose={() => setModal(null)}
            />
          )}

          {modal === 'contact' && (
            <form className="space-y-4" onSubmit={saveContact}>
              {contactFormError && (
                <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                  {contactFormError}
                </div>
              )}
              <Field label="Full Name / Business Title *">
                <input
                  className={input}
                  required
                  type="text"
                  disabled={contactSubmitting}
                  placeholder={page === 'Suppliers' ? 'e.g. Southern Auto Distributors' : 'e.g. Rahul Sharma'}
                  value={contact.name}
                  onChange={e => setContact({ ...contact, name: e.target.value })}
                />
              </Field>

              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Mobile / WhatsApp Number *">
                  <input
                    className={input}
                    required
                    type="text"
                    disabled={contactSubmitting}
                    placeholder="e.g. 080 2244 5566"
                    value={contact.phone}
                    onChange={e => setContact({ ...contact, phone: e.target.value })}
                  />
                </Field>
                <Field label="Email Address">
                  <input
                    className={input}
                    type="email"
                    disabled={contactSubmitting}
                    placeholder="e.g. sales@vendor.example"
                    value={contact.email}
                    onChange={e => setContact({ ...contact, email: e.target.value })}
                  />
                </Field>
              </div>

              <Field label="Shop / Delivery Address">
                <input
                  className={input}
                  type="text"
                  disabled={contactSubmitting}
                  placeholder="Street, area, city"
                  value={contact.address}
                  onChange={e => setContact({ ...contact, address: e.target.value })}
                />
              </Field>

              <Field label="GSTIN (Tax Number)">
                <input
                  className={input}
                  type="text"
                  disabled={contactSubmitting}
                  placeholder="Optional 15-character GSTIN"
                  value={contact.gst}
                  onChange={e => setContact({ ...contact, gst: e.target.value })}
                />
              </Field>

              {contact.id && (
                <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-600">
                  Current Balance: <strong className="font-mono text-slate-900">{money(contact.balance)}</strong> (read-only)
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                {contact.id && admin && (!('isActive' in contact) || (contact as UiContact).isActive !== false) && (
                  <button
                    type="button"
                    disabled={contactSubmitting}
                    className={danger}
                    onClick={() => void deactivateApiContact(Number(contact.id))}
                  >
                    {contactSubmitting ? 'Processing...' : `Deactivate ${page === 'Suppliers' ? 'Supplier' : 'Customer'}`}
                  </button>
                )}
                <div className="ml-auto flex flex-wrap items-center gap-2">
                  <button type="button" className={secondary} disabled={contactSubmitting} onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className={primary} type="submit" disabled={contactSubmitting}>
                    {contactSubmitting ? 'Saving...' : 'Save Contact Information'}
                  </button>
                </div>
              </div>
            </form>
          )}

          {modal === 'supplier_details' && (() => {
            const vendorPurchases = supplierHistoryItems;
            const vendorTotal = vendorPurchases.reduce((acc, p) => acc + p.totalAmount, 0);

            return (
              <div className="space-y-4 text-xs">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="text-base font-bold text-slate-900">{contact.name}</h3>
                      <p className="mt-1 text-slate-600">{contact.address || 'Address not listed'}</p>
                    </div>
                    {contact.gst ? (
                      <Badge tone="slate">GSTIN: {contact.gst}</Badge>
                    ) : (
                      <Badge tone="amber">GSTIN Unregistered</Badge>
                    )}
                  </div>
                  <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 border-t border-slate-200/80 pt-2.5 text-slate-700">
                    <span className="font-mono">{contact.phone}</span>
                    <span>{contact.email || 'No email on file'}</span>
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div className="rounded-xl border border-slate-200/90 bg-white p-3.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
                      Recent Purchases
                    </p>
                    <p className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">
                      {supplierHistoryLoading ? '—' : `${vendorPurchases.length} ${vendorPurchases.length === 1 ? 'order' : 'orders'}`}
                    </p>
                    <p className="mt-0.5 font-mono text-[11px] text-slate-500 tabular-nums">
                      {supplierHistoryLoading ? 'Loading...' : money(vendorTotal)}
                    </p>
                  </div>
                  <div className="rounded-xl border border-slate-200/90 bg-white p-3.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Outstanding Balance</p>
                    <p
                      className={`mt-1 font-mono text-lg font-bold tabular-nums ${
                        contact.balance > 0 ? 'text-rose-600' : 'text-slate-900'
                      }`}
                    >
                      {money(contact.balance)}
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      {contact.balance > 0 ? 'Payable to supplier' : 'Account settled'}
                    </p>
                  </div>
                </div>

                <div className="overflow-hidden rounded-xl border border-slate-200/90">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-3.5 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                    <span>Purchase History</span>
                    <span className="font-normal normal-case tracking-normal text-slate-400">
                      Latest 20 orders from server
                    </span>
                  </div>
                  {supplierHistoryError ? (
                    <div className="flex items-center justify-between gap-2 bg-red-50 px-4 py-4 text-red-700">
                      <span>{supplierHistoryError}</span>
                      <button
                        type="button"
                        onClick={() => void loadSupplierPurchaseHistory(Number(contact.id))}
                        className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100"
                      >
                        Retry
                      </button>
                    </div>
                  ) : supplierHistoryLoading ? (
                    <p className="bg-white px-4 py-6 text-center text-slate-500">
                      Loading supplier purchase history...
                    </p>
                  ) : vendorPurchases.length ? (
                    <div className="max-h-52 divide-y divide-slate-100 overflow-y-auto bg-white">
                      {vendorPurchases.map(p => (
                        <div key={p.id} className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                          <div className="min-w-0">
                            <p className="truncate font-semibold text-slate-900">
                              <span className="font-mono text-blue-600">{p.purchaseNumber}</span> · {p.items.length}{' '}
                              {p.items.length === 1 ? 'item' : 'items'}
                            </p>
                            <p className="mt-0.5 text-[11px] text-slate-500">
                              {dateLabel(p.purchasedAt)} · +{p.totalUnits} units
                            </p>
                          </div>
                          <strong className="shrink-0 font-mono text-slate-900 tabular-nums">
                            {money(p.totalAmount)}
                          </strong>
                        </div>
                      ))}
                    </div>
                  ) : (
                    <p className="bg-white px-4 py-6 text-center text-slate-500">
                      No purchases recorded from this supplier yet.
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <button type="button" className={secondary} onClick={() => window.print()}>
                      Print Statement
                    </button>
                    <span className="text-[11px] text-slate-500">Supplier balance is read-only.</span>
                  </div>
                  <div className="flex gap-2">
                    {admin && (
                      <button
                        type="button"
                        className={secondary}
                        onClick={() => {
                          setContactFormError(null);
                          setModal('contact');
                        }}
                      >
                        Edit Supplier
                      </button>
                    )}
                    <button type="button" className={secondary} onClick={() => setModal(null)}>
                      Close
                    </button>
                  </div>
                </div>
              </div>
            );
          })()}

          {modal === 'ledger' && (() => {
            const allCustomerInvoices = customerLedgerInvoices;
            const activeCustomerInvoices = allCustomerInvoices.filter(i => i.returnStatus !== 'full');
            const returnedCount = allCustomerInvoices.length - activeCustomerInvoices.length;
            const custTotalSales = activeCustomerInvoices.reduce((acc, i) => acc + Number(i.totalAmount), 0);
            const openCustomerInvoicesCount = activeCustomerInvoices.filter(
              i => (Number(i.balanceDue) || 0) > 0
            ).length;

            return (
              <div className="space-y-4 text-xs">
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h3 className="text-base font-bold text-slate-900">{contact.name}</h3>
                      <p className="mt-1 text-slate-600">{contact.address || 'Address not listed'}</p>
                    </div>
                    {contact.gst ? (
                      <Badge tone="slate">GSTIN: {contact.gst}</Badge>
                    ) : (
                      <Badge tone="amber">Retail Account</Badge>
                    )}
                  </div>
                  <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1 border-t border-slate-200/80 pt-2.5 text-slate-700">
                    <span className="font-mono">{contact.phone}</span>
                    <span>{contact.email || 'No email on file'}</span>
                  </div>
                </div>

                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div className="rounded-xl border border-slate-200/90 bg-white p-3.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Recent Orders</p>
                    <p className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">
                      {customerLedgerLoading ? '—' : activeCustomerInvoices.length}
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      {customerLedgerLoading
                        ? 'Loading...'
                        : returnedCount > 0
                        ? `${returnedCount} returned`
                        : 'Active invoices'}
                    </p>
                  </div>

                  <div className="rounded-xl border border-slate-200/90 bg-white p-3.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Purchase Value</p>
                    <p className="mt-1 font-mono text-lg font-bold text-slate-900 tabular-nums">
                      {customerLedgerLoading ? '—' : money(custTotalSales)}
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      {customerLedgerLoading
                        ? 'Loading...'
                        : openCustomerInvoicesCount > 0
                        ? `${openCustomerInvoicesCount} with balance due`
                        : 'No open invoice dues'}
                    </p>
                  </div>

                  <div className="rounded-xl border border-slate-200/90 bg-white p-3.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Outstanding Due</p>
                    <p
                      className={`mt-1 font-mono text-lg font-bold tabular-nums ${
                        contact.balance > 0 ? 'text-rose-600' : 'text-emerald-700'
                      }`}
                    >
                      {money(contact.balance)}
                    </p>
                    <p className="mt-0.5 text-[11px] text-slate-500">
                      {contact.balance > 0 ? 'Balance pending' : 'Account settled'}
                    </p>
                  </div>
                </div>

                <div className="overflow-hidden rounded-xl border border-slate-200/90">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-3.5 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                    <span>Invoice History</span>
                    <span className="font-normal normal-case tracking-normal text-slate-400">
                      Latest 20 invoices from server
                    </span>
                  </div>
                  {customerLedgerError ? (
                    <div className="flex items-center justify-between gap-2 bg-red-50 px-4 py-4 text-red-700">
                      <span>{customerLedgerError}</span>
                      <button
                        type="button"
                        onClick={() => void loadCustomerLedgerInvoices(Number(contact.id))}
                        className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100"
                      >
                        Retry
                      </button>
                    </div>
                  ) : customerLedgerLoading ? (
                    <p className="bg-white px-4 py-6 text-center text-slate-500">
                      Loading customer invoice history...
                    </p>
                  ) : allCustomerInvoices.length ? (
                    <div className="max-h-48 divide-y divide-slate-100 overflow-y-auto bg-white">
                      {allCustomerInvoices.map(i => {
                        const invDue = Number(i.balanceDue) || 0;
                        return (
                          <div key={i.id} className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                            <div className="min-w-0">
                              <p className="flex flex-wrap items-center gap-1.5 font-semibold text-slate-900">
                                <span className="font-mono text-blue-600">{i.invoiceNumber}</span>
                                <span>· {i.paymentMethod}</span>
                                <Badge
                                  tone={
                                    i.paymentStatus === 'paid'
                                      ? 'green'
                                      : i.paymentStatus === 'partial'
                                      ? 'amber'
                                      : 'red'
                                  }
                                >
                                  {i.paymentStatus === 'paid'
                                    ? 'Paid'
                                    : i.paymentStatus === 'partial'
                                    ? 'Partial'
                                    : 'Unpaid'}
                                </Badge>
                                {i.returnStatus !== 'none' && (
                                  <Badge tone="amber">
                                    {i.returnStatus === 'full' ? 'Returned' : 'Partial Return'}
                                  </Badge>
                                )}
                              </p>
                              <p className="mt-0.5 text-[11px] text-slate-500">
                                {dateLabel(i.issuedAt)}
                                {invDue > 0 && i.returnStatus !== 'full'
                                  ? ` · Due ${money(invDue)}`
                                  : ' · Settled'}
                              </p>
                            </div>
                            <strong className="shrink-0 font-mono text-slate-900 tabular-nums">
                              {money(Number(i.totalAmount))}
                            </strong>
                          </div>
                        );
                      })}
                    </div>
                  ) : (
                    <p className="bg-white px-4 py-6 text-center text-slate-500">
                      No invoices recorded for this customer yet.
                    </p>
                  )}
                </div>

                {(admin || canBill) && (
                  <div className="overflow-hidden rounded-xl border border-slate-200/90">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-3.5 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                      <span>Payment History</span>
                      <span className="font-normal normal-case tracking-normal text-slate-400">
                        {customerPaymentsPagination.total} recorded{' '}
                        {customerPaymentsPagination.total === 1 ? 'payment' : 'payments'}
                      </span>
                    </div>
                    {customerPaymentsError ? (
                      <div className="flex items-center justify-between gap-2 bg-red-50 px-4 py-4 text-red-700">
                        <span>{customerPaymentsError}</span>
                        <button
                          type="button"
                          onClick={() => void loadCustomerPayments(Number(contact.id), customerPaymentsPage)}
                          className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                        >
                          Retry
                        </button>
                      </div>
                    ) : customerPaymentsLoading ? (
                      <p className="bg-white px-4 py-6 text-center text-slate-500">
                        Loading payment history...
                      </p>
                    ) : customerPayments.length ? (
                      <>
                        <div className="max-h-56 divide-y divide-slate-100 overflow-y-auto bg-white">
                          {customerPayments.map(p => (
                            <div key={p.id} className="flex items-start justify-between gap-3 px-3.5 py-2.5">
                              <div className="min-w-0 space-y-1">
                                <p className="flex flex-wrap items-center gap-1.5 font-semibold text-slate-900">
                                  <span className="font-mono text-blue-600">{p.paymentNumber}</span>
                                  <Badge tone="slate">{p.paymentMethod}</Badge>
                                </p>
                                <p className="text-[11px] text-slate-500">
                                  {p.paidAt ? dateLabel(p.paidAt) : 'Recorded'}
                                  {p.createdByName ? ` · By ${p.createdByName}` : ''}
                                </p>
                                {p.notes && <p className="text-[11px] text-slate-600">Note: {p.notes}</p>}
                                {p.allocations.length > 0 && (
                                  <div className="flex flex-wrap gap-1 pt-0.5">
                                    {p.allocations.map(alloc => (
                                      <span
                                        key={alloc.id}
                                        className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-700"
                                      >
                                        {alloc.invoiceNumber || `#${alloc.invoiceId}`}: {money(Number(alloc.allocatedAmount))}
                                      </span>
                                    ))}
                                  </div>
                                )}
                              </div>
                              <div className="flex shrink-0 flex-col items-end gap-1">
                                <strong className="font-mono text-emerald-700 tabular-nums">
                                  {money(Number(p.amount))}
                                </strong>
                                <button
                                  type="button"
                                  className="rounded-md border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
                                  onClick={() =>
                                    setPaymentReceipt({
                                      payment: p,
                                      customer: { name: contact.name, phone: contact.phone },
                                      remainingBalance: contact.balance,
                                    })
                                  }
                                >
                                  Receipt
                                </button>
                              </div>
                            </div>
                          ))}
                        </div>
                        {customerPaymentsPagination.pages > 1 && (
                          <div className="flex items-center justify-between border-t border-slate-100 bg-slate-50 px-3.5 py-2 text-[11px] text-slate-600">
                            <span>
                              Page {customerPaymentsPagination.page} of {customerPaymentsPagination.pages}
                            </span>
                            <div className="flex gap-1.5">
                              <button
                                type="button"
                                disabled={customerPaymentsPage <= 1 || customerPaymentsLoading}
                                onClick={() => void loadCustomerPayments(Number(contact.id), customerPaymentsPage - 1)}
                                className="rounded border border-slate-200 bg-white px-2 py-0.5 font-semibold text-slate-700 disabled:opacity-50 cursor-pointer"
                              >
                                Previous
                              </button>
                              <button
                                type="button"
                                disabled={
                                  customerPaymentsPage >= customerPaymentsPagination.pages || customerPaymentsLoading
                                }
                                onClick={() => void loadCustomerPayments(Number(contact.id), customerPaymentsPage + 1)}
                                className="rounded border border-slate-200 bg-white px-2 py-0.5 font-semibold text-slate-700 disabled:opacity-50 cursor-pointer"
                              >
                                Next
                              </button>
                            </div>
                          </div>
                        )}
                      </>
                    ) : (
                      <p className="bg-white px-4 py-6 text-center text-slate-500">
                        No subsequent customer payments recorded yet.
                      </p>
                    )}
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <button type="button" className={secondary} onClick={() => window.print()}>
                      Print Statement
                    </button>
                    <span className="text-[11px] text-slate-500">Customer balance is read-only.</span>
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {(admin || canBill) &&
                      (contact.balance > 0 ||
                        Boolean(
                          authUser?.id &&
                            authShop?.id &&
                            ambiguousPaymentAttempts[
                              getPaymentAttemptScopeKey(authUser.id, authShop.id, contact.id)
                            ]
                        )) && (
                        <button
                          type="button"
                          className={primary}
                          onClick={() => openRecordPaymentForCustomer(contact)}
                        >
                          {authUser?.id &&
                          authShop?.id &&
                          ambiguousPaymentAttempts[
                            getPaymentAttemptScopeKey(authUser.id, authShop.id, contact.id)
                          ]
                            ? 'Reconcile Payment'
                            : 'Record Payment'}
                        </button>
                      )}
                    {(admin || canBill) && (
                      <button
                        type="button"
                        className={secondary}
                        onClick={() => {
                          setContactFormError(null);
                          setModal('contact');
                        }}
                      >
                        Edit Customer
                      </button>
                    )}
                    <button type="button" className={secondary} onClick={() => setModal(null)}>
                      Close
                    </button>
                  </div>
                </div>
              </div>
            );
          })()}

          {modal === 'purchase' && (() => {
            const initialLoading =
              (purchaseSupplierSearchLoading || purchaseProductSearchLoading) &&
              !purchaseFormSuppliers.length &&
              !purchaseFormProducts.length &&
              !purchaseSupplierQuery.trim() &&
              !purchaseProductQuery.trim();
            if (initialLoading) {
              return (
                <div className="p-6 text-center text-xs text-slate-500" role="status">
                  Loading suppliers and spare parts...
                </div>
              );
            }
            const noCatalogSuppliers =
              !purchaseSupplierSearchLoading &&
              !purchaseSupplierSearchError &&
              !purchaseSupplierQuery.trim() &&
              purchaseFormSuppliers.length === 0;
            const noCatalogProducts =
              !purchaseProductSearchLoading &&
              !purchaseProductSearchError &&
              !purchaseProductQuery.trim() &&
              purchaseFormProducts.length === 0;
            if (noCatalogSuppliers || noCatalogProducts) {
              const bothMissing = noCatalogSuppliers && noCatalogProducts;
              return (
                <div className="space-y-4 text-xs">
                  <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-slate-700">
                    <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-amber-100 text-amber-700">
                      <Icon name="alert" className="h-4 w-4" />
                    </span>
                    <div className="min-w-0 flex-1 space-y-1">
                      <p className="text-sm font-bold text-slate-900">
                        {bothMissing
                          ? 'Register a Supplier and Spare Part First'
                          : noCatalogSuppliers
                            ? 'No Suppliers Registered'
                            : 'No Spare Parts Catalogued'}
                      </p>
                      <p className="leading-relaxed text-slate-600">
                        {bothMissing
                          ? 'Recording a purchase requires at least one active supplier and one active spare part.'
                          : noCatalogSuppliers
                            ? 'An active supplier must be registered before you can record an incoming purchase.'
                            : 'An active spare part must be registered in the catalogue before you can record an incoming purchase.'}
                      </p>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                    <button type="button" className={secondary} onClick={() => setModal(null)}>
                      Cancel
                    </button>
                    {noCatalogSuppliers && (
                      <button
                        type="button"
                        className={primary}
                        onClick={() => {
                          setModal(null);
                          navigate('Suppliers');
                        }}
                      >
                        Go to Suppliers
                      </button>
                    )}
                    {noCatalogProducts && (
                      <button
                        type="button"
                        className={primary}
                        onClick={() => {
                          setModal(null);
                          navigate('Products');
                        }}
                      >
                        Go to Products
                      </button>
                    )}
                  </div>
                </div>
              );
            }

            const supplierOptions = mergeSelectedOption(purchaseFormSuppliers, [purchaseSelectedSupplierCache]);
            const selectedVendor =
              supplierOptions.find(s => s.id === purchaseFormSupplierId) || purchaseSelectedSupplierCache;
            const productById = new Map<string, Product>();
            for (const p of Object.values(purchaseSelectedProductsMap)) {
              productById.set(p.id, p);
            }
            for (const p of purchaseFormProducts) {
              productById.set(p.id, p);
            }
            const estimatedTotal = purchaseFormLines.reduce((sum, line) => {
              const prod = productById.get(line.productId);
              const validQty = Number.isInteger(line.quantity) && line.quantity >= 1 ? line.quantity : 0;
              return sum + (prod?.cost || 0) * validQty;
            }, 0);
            const nextUnusedProduct = purchaseFormProducts.find(
              p => !purchaseFormLines.some(line => line.productId === p.id)
            );

            return (
              <form className="space-y-4" onSubmit={createApiPurchase}>
                {purchaseFormError && (
                  <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                    {purchaseFormError}
                  </div>
                )}

                <div className="space-y-2 rounded-xl border border-slate-200/90 bg-slate-50/50 p-3">
                  <Field label="Find Supplier">
                    <div className="relative">
                      <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                      <input
                        aria-label="Search suppliers for purchase"
                        className={`${input} pl-9`}
                        type="text"
                        disabled={purchaseFormSubmitting}
                        placeholder="Search supplier by name, phone, email, or GSTIN..."
                        value={purchaseSupplierQuery}
                        onChange={e => setPurchaseSupplierQuery(e.target.value)}
                      />
                    </div>
                  </Field>

                  {purchaseSupplierSearchError && (
                    <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                      <span>{purchaseSupplierSearchError}</span>
                      <button
                        type="button"
                        onClick={() => void searchPurchaseSuppliers(purchaseSupplierQuery, 1, false)}
                        className="rounded border border-red-200 bg-white px-2 py-0.5 text-[11px] font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                      >
                        Retry
                      </button>
                    </div>
                  )}

                  {purchaseSupplierSearchLoading && (
                    <p className="text-[11px] text-slate-500" role="status">
                      Searching suppliers...
                    </p>
                  )}

                  {!purchaseSupplierSearchLoading && !purchaseSupplierSearchError && purchaseFormSuppliers.length === 0 && purchaseSupplierQuery.trim() && (
                    <p className="text-[11px] font-medium text-slate-500">No matching suppliers found.</p>
                  )}

                  <Field label="Supplier Vendor *">
                    <select
                      required
                      disabled={purchaseFormSubmitting || supplierOptions.length === 0}
                      className={input}
                      value={purchaseFormSupplierId}
                      onChange={e => {
                        const nextId = e.target.value;
                        setPurchaseFormSupplierId(nextId);
                        const chosen = supplierOptions.find(s => s.id === nextId) || null;
                        if (chosen) setPurchaseSelectedSupplierCache(chosen);
                      }}
                    >
                      {supplierOptions.map(s => (
                        <option key={s.id} value={s.id}>
                          {s.name}
                        </option>
                      ))}
                    </select>
                  </Field>

                  <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
                    <span>
                      {selectedVendor ? (
                        <>
                          {selectedVendor.phone || 'Phone unlisted'} · Payable:{' '}
                          <strong className="font-mono text-slate-900">{money(selectedVendor.balance)}</strong>
                        </>
                      ) : (
                        'Select a supplier'
                      )}
                    </span>
                    {purchaseSupplierPagination.page < purchaseSupplierPagination.pages && (
                      <button
                        type="button"
                        disabled={purchaseSupplierSearchLoading || purchaseFormSubmitting}
                        onClick={() =>
                          void searchPurchaseSuppliers(
                            purchaseSupplierQuery,
                            purchaseSupplierPagination.page + 1,
                            true
                          )
                        }
                        className="font-semibold text-blue-600 hover:text-blue-800 hover:underline disabled:opacity-50 cursor-pointer"
                      >
                        Load more suppliers
                      </button>
                    )}
                  </div>
                </div>

                <div className="space-y-2.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-slate-700">Purchase Line Items *</span>
                    <button
                      type="button"
                      disabled={purchaseFormSubmitting || !nextUnusedProduct}
                      className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-[11px] font-semibold text-blue-700 hover:bg-blue-100 disabled:opacity-50 cursor-pointer"
                      onClick={() => {
                        if (!nextUnusedProduct) return;
                        setPurchaseSelectedProductsMap(prev => ({ ...prev, [nextUnusedProduct.id]: nextUnusedProduct }));
                        setPurchaseFormLines(lines => [...lines, { productId: nextUnusedProduct.id, quantity: 1 }]);
                      }}
                    >
                      <Icon name="plus" className="h-3 w-3" />
                      Add Part Line
                    </button>
                  </div>

                  <div className="space-y-2 rounded-xl border border-slate-200/90 bg-slate-50/50 p-3">
                    <Field label="Find Spare Parts">
                      <div className="relative">
                        <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                        <input
                          aria-label="Search spare parts for purchase"
                          className={`${input} pl-9`}
                          type="text"
                          disabled={purchaseFormSubmitting}
                          placeholder="Search part by name, SKU, barcode, or brand..."
                          value={purchaseProductQuery}
                          onChange={e => setPurchaseProductQuery(e.target.value)}
                        />
                      </div>
                    </Field>

                    {purchaseProductSearchError && (
                      <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                        <span>{purchaseProductSearchError}</span>
                        <button
                          type="button"
                          onClick={() => void searchPurchaseProducts(purchaseProductQuery, 1, false)}
                          className="rounded border border-red-200 bg-white px-2 py-0.5 text-[11px] font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                        >
                          Retry
                        </button>
                      </div>
                    )}

                    <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500">
                      <span>
                        {purchaseProductSearchLoading
                          ? 'Searching spare parts...'
                          : !purchaseProductSearchError && purchaseFormProducts.length === 0 && purchaseProductQuery.trim()
                          ? 'No matching spare parts found.'
                          : `Showing ${purchaseFormProducts.length} of ${purchaseProductPagination.total} parts`}
                      </span>
                      {purchaseProductPagination.page < purchaseProductPagination.pages && (
                        <button
                          type="button"
                          disabled={purchaseProductSearchLoading || purchaseFormSubmitting}
                          onClick={() =>
                            void searchPurchaseProducts(
                              purchaseProductQuery,
                              purchaseProductPagination.page + 1,
                              true
                            )
                          }
                          className="font-semibold text-blue-600 hover:text-blue-800 hover:underline disabled:opacity-50 cursor-pointer"
                        >
                          Load more parts
                        </button>
                      )}
                    </div>
                  </div>

                  {purchaseFormLines.map((line, idx) => {
                    const lineSelectedProd = productById.get(line.productId) || null;
                    const lineOptions = mergeSelectedOption(purchaseFormProducts, [lineSelectedProd]);
                    const lineProd = lineSelectedProd;
                    const lineQty = Number.isInteger(line.quantity) && line.quantity >= 1 ? line.quantity : 0;
                    const lineTotal = (lineProd?.cost || 0) * lineQty;
                    return (
                      <div key={idx} className="space-y-2 rounded-xl border border-slate-200/90 bg-slate-50/60 p-3">
                        <div className="grid gap-2.5 sm:grid-cols-[minmax(0,1fr)_110px]">
                          <Field label={`Spare Part #${idx + 1}`}>
                            <select
                              required
                              disabled={purchaseFormSubmitting || lineOptions.length === 0}
                              className={input}
                              value={line.productId}
                              onChange={e => {
                                const nextPid = e.target.value;
                                const chosenProd = productById.get(nextPid);
                                if (chosenProd) {
                                  setPurchaseSelectedProductsMap(prev => ({ ...prev, [nextPid]: chosenProd }));
                                }
                                setPurchaseFormLines(prev =>
                                  prev.map((item, i) => (i === idx ? { ...item, productId: nextPid } : item))
                                );
                              }}
                            >
                              {lineOptions.map(p => (
                                <option value={p.id} key={p.id}>
                                  {p.name} ({p.sku})
                                </option>
                              ))}
                            </select>
                          </Field>
                          <Field label="Quantity *">
                            <input
                              required
                              disabled={purchaseFormSubmitting}
                              className={input}
                              type="number"
                              min="1"
                              step="1"
                              value={line.quantity}
                              onChange={e =>
                                setPurchaseFormLines(prev =>
                                  prev.map((item, i) =>
                                    i === idx ? { ...item, quantity: Number(e.target.value) } : item
                                  )
                                )
                              }
                            />
                          </Field>
                        </div>

                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
                          <span>
                            {lineProd ? (
                              <>
                                In stock: <strong className="font-mono text-slate-800">{lineProd.stock}</strong> · Unit Cost (from catalogue):{' '}
                                <strong className="font-mono text-slate-900">{money(lineProd.cost)}</strong>
                              </>
                            ) : (
                              'Select a part'
                            )}
                          </span>
                          <div className="flex items-center gap-2">
                            <span className="font-mono font-semibold text-slate-900">
                              Line: {money(lineTotal)}
                            </span>
                            {purchaseFormLines.length > 1 && (
                              <button
                                type="button"
                                disabled={purchaseFormSubmitting}
                                className="rounded px-1.5 py-0.5 text-[11px] font-semibold text-rose-600 hover:bg-rose-50 cursor-pointer"
                                onClick={() =>
                                  setPurchaseFormLines(prev => prev.filter((_, i) => i !== idx))
                                }
                              >
                                Remove
                              </button>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>

                <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs">
                  <div className="flex items-center justify-between text-slate-600">
                    <span>Estimated Purchase Total ({purchaseFormLines.length} {purchaseFormLines.length === 1 ? 'line' : 'lines'})</span>
                    <strong className="font-mono text-base text-slate-900 tabular-nums">{money(estimatedTotal)}</strong>
                  </div>
                  <p className="mt-1 text-[11px] text-slate-500">
                    Backend calculates authoritative totals from product cost price, increases stock, and updates supplier balance atomically.
                  </p>
                </div>

                <div className="flex flex-wrap items-center justify-end gap-2 pt-1">
                  <button type="button" className={secondary} disabled={purchaseFormSubmitting} onClick={() => setModal(null)}>
                    Cancel
                  </button>
                  <button className={primary} type="submit" disabled={purchaseFormSubmitting}>
                    {purchaseFormSubmitting ? 'Recording...' : 'Confirm Inward Stock'}
                  </button>
                </div>
              </form>
            );
          })()}

          {modal === 'purchase_details' && selectedApiPurchase && (
            <div className="space-y-4 text-xs">
              {purchaseDetailError && (
                <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                  {purchaseDetailError}
                </div>
              )}
              {purchaseDetailLoading && (
                <p className="text-xs text-slate-500" role="status">
                  Loading latest purchase details...
                </p>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                <div>
                  <p className="font-mono text-sm font-bold text-blue-700">{selectedApiPurchase.purchaseNumber}</p>
                  <p className="mt-0.5 text-slate-500">
                    {selectedApiPurchase.purchasedAt
                      ? `Received ${dateLabel(selectedApiPurchase.purchasedAt)} · `
                      : ''}
                    {selectedApiPurchase.supplierName}
                  </p>
                </div>
                <div className="text-right">
                  <span className="block font-semibold text-slate-600">Overall Purchase Total</span>
                  <strong className="font-mono text-base font-bold text-slate-900 tabular-nums">
                    {money(selectedApiPurchase.totalAmount)}
                  </strong>
                </div>
              </div>

              <div className="overflow-hidden rounded-xl border border-slate-200/90">
                <div className="border-b border-slate-100 bg-slate-50 px-3.5 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                  Purchased Items ({selectedApiPurchase.items.length})
                </div>
                <div className="max-h-56 divide-y divide-slate-100 overflow-y-auto bg-white">
                  {selectedApiPurchase.items.map(item => (
                    <div key={item.id} className="flex items-center justify-between gap-3 px-3.5 py-2.5">
                      <div className="min-w-0">
                        <p className="font-semibold text-slate-900">{item.productName}</p>
                        <p className="mt-0.5 font-mono text-[11px] text-slate-500">
                          {item.quantity} {item.quantity === 1 ? 'unit' : 'units'} × {money(item.unitCost)}
                        </p>
                      </div>
                      <strong className="shrink-0 font-mono text-slate-900 tabular-nums">
                        {money(item.lineTotal)}
                      </strong>
                    </div>
                  ))}
                </div>
              </div>

              <div className="flex justify-end pt-1">
                <button type="button" className={secondary} onClick={() => setModal(null)}>
                  Close
                </button>
              </div>
            </div>
          )}

          {modal === 'adjust' && (() => {
            const adjustPool = buildAdjustPartPool(adjustSearchResults, found, adjustSearch);
            const selectedAdjustPart =
              (found && adjustPool.find(p => p.id === found.id)) || adjustPool[0] || null;
            return (
              <form
                className="space-y-4"
                onSubmit={e => {
                  e.preventDefault();
                  void adjustStock(qty, adjustReason);
                }}
              >
                {adjustError && (
                  <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                    {adjustError}
                  </div>
                )}
                <Field label="Find Spare Part">
                  <div className="relative">
                    <Icon name="search" className="absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
                    <input
                      aria-label="Search part to adjust"
                      className={`${input} pl-9`}
                      type="text"
                      disabled={adjustSubmitting}
                      placeholder="Search by name, SKU, or barcode..."
                      value={adjustSearch}
                      onChange={e => setAdjustSearch(e.target.value)}
                    />
                  </div>
                </Field>

                {adjustSearchError && (
                  <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700">
                    <span>{adjustSearchError}</span>
                    <button
                      type="button"
                      onClick={() => void loadAdjustSearchResults(adjustSearch)}
                      className="rounded-lg border border-red-200 bg-white px-2.5 py-1 text-xs font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                    >
                      Retry
                    </button>
                  </div>
                )}

                {adjustSearchLoading && (
                  <p className="text-xs text-slate-500" role="status">
                    Searching spare parts...
                  </p>
                )}

                {!adjustSearchLoading && !adjustSearchError && adjustPool.length === 0 ? (
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-center text-xs text-slate-600">
                    {adjustSearch.trim() ? (
                      <p className="font-semibold text-slate-700">No matching spare parts found</p>
                    ) : (
                      <div className="space-y-2">
                        <p className="font-semibold text-slate-700">No spare parts catalogued</p>
                        <button
                          type="button"
                          className={primary}
                          onClick={() => {
                            setModal(null);
                            navigate('Products');
                          }}
                        >
                          Go to Products
                        </button>
                      </div>
                    )}
                  </div>
                ) : (
                  <>
                    <Field label="Select Part">
                      <select
                        className={input}
                        disabled={adjustSubmitting || adjustPool.length === 0}
                        value={selectedAdjustPart?.id || ''}
                        onChange={e => setFound(adjustPool.find(p => p.id === e.target.value) || null)}
                      >
                        {adjustPool.map(p => (
                          <option key={p.id} value={p.id}>
                            {p.name} — {p.sku} / {p.barcode} (Current: {p.stock} units)
                          </option>
                        ))}
                      </select>
                    </Field>
                    {selectedAdjustPart && (
                      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200/80 bg-slate-50/80 px-3 py-2 text-[11px] text-slate-600">
                        <span>
                          SKU: <strong className="font-mono text-slate-800">{selectedAdjustPart.sku}</strong> · Barcode:{' '}
                          <strong className="font-mono text-slate-800">{selectedAdjustPart.barcode}</strong>
                        </span>
                        <span>
                          Current Stock: <strong className="font-mono text-slate-900">{selectedAdjustPart.stock} units</strong>
                        </span>
                      </div>
                    )}
                  </>
                )}

                <Field label="Adjustment Quantity (+ to add, − to deduct)">
                  <input
                    className={input}
                    type="number"
                    step="1"
                    required
                    disabled={adjustSubmitting}
                    value={qty}
                    onChange={e => setQty(Number(e.target.value))}
                  />
                </Field>
                <Field label="Adjustment Reason *">
                  <input
                    className={input}
                    type="text"
                    required
                    maxLength={255}
                    disabled={adjustSubmitting}
                    placeholder="e.g. Physical count correction"
                    value={adjustReason}
                    onChange={e => setAdjustReason(e.target.value)}
                  />
                </Field>
                <button className={`${primary} w-full`} type="submit" disabled={adjustSubmitting || !selectedAdjustPart}>
                  {adjustSubmitting ? 'Applying...' : 'Apply Stock Adjustment'}
                </button>
              </form>
            );
          })()}

          {modal === 'staff' && (
            <form className="space-y-4" onSubmit={handleInviteSubmit}>
              {inviteError && (
                <div
                  role="alert"
                  className={`rounded-xl border px-3.5 py-2.5 text-xs ${
                    inviteAmbiguous
                      ? 'border-amber-200 bg-amber-50 text-amber-900'
                      : 'border-red-200 bg-red-50 text-red-700'
                  }`}
                >
                  {inviteError}
                </div>
              )}

              <Field label="Staff Full Name">
                <input
                  className={input}
                  name="name"
                  required
                  value={inviteFullName}
                  onChange={e => setInviteFullName(e.target.value)}
                  placeholder="e.g. Ramesh Kumar"
                  disabled={inviteSubmitting}
                />
              </Field>
              <Field label="Email Address">
                <input
                  className={input}
                  name="email"
                  type="email"
                  required
                  value={inviteEmail}
                  onChange={e => setInviteEmail(e.target.value)}
                  placeholder="e.g. ramesh@shop.com"
                  disabled={inviteSubmitting}
                />
              </Field>
              <Field label="Assigned Role">
                <select
                  className={input}
                  name="role"
                  value={inviteRole}
                  onChange={e =>
                    setInviteRole(e.target.value as Exclude<BackendRole, 'Shop Owner'>)
                  }
                  disabled={inviteSubmitting}
                >
                  <option value="Billing Staff">Billing Staff</option>
                  <option value="Viewer">Viewer</option>
                  {authRole === 'Shop Owner' && <option value="Admin">Admin</option>}
                </select>
              </Field>
              <div className="flex flex-wrap justify-end gap-2 pt-1">
                <button
                  type="button"
                  className={secondary}
                  disabled={inviteSubmitting}
                  onClick={() => setModal(null)}
                >
                  Close
                </button>
                <button className={primary} type="submit" disabled={inviteSubmitting}>
                  {inviteSubmitting ? 'Sending Invitation...' : 'Send Invitation'}
                </button>
              </div>
            </form>
          )}

          {modal === 'api_staff_details' && (
            <div className="space-y-4 text-xs text-slate-700">
              {apiStaffDetailLoading && (
                <p className="text-slate-500">Loading latest membership details...</p>
              )}
              {apiStaffDetailError && (
                <div
                  role="alert"
                  className="flex items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-red-700"
                >
                  <span>{apiStaffDetailError}</span>
                  {apiSelectedStaff && (
                    <button
                      type="button"
                      className={secondary}
                      onClick={() => void openApiStaffDetail(apiSelectedStaff.id, apiSelectedStaff)}
                    >
                      Retry
                    </button>
                  )}
                </div>
              )}
              {apiSelectedStaff && (
                <div className="grid gap-3 rounded-xl border border-slate-200 bg-slate-50/70 p-4 sm:grid-cols-2">
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                      Full Name
                    </p>
                    <p className="mt-0.5 text-sm font-bold text-slate-900">
                      {apiSelectedStaff.display_name}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                      Email
                    </p>
                    <p className="mt-0.5 text-sm text-slate-800">{apiSelectedStaff.email ?? '—'}</p>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                      Role
                    </p>
                    <p className="mt-0.5 font-semibold text-slate-900">{apiSelectedStaff.role}</p>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                      Membership Status
                    </p>
                    <p className="mt-0.5 font-semibold text-slate-900">
                      {apiSelectedStaff.is_active ? 'Active' : 'Inactive'}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                      Membership ID / User ID
                    </p>
                    <p className="mt-0.5 font-mono text-slate-700">
                      #{apiSelectedStaff.id} / User #{apiSelectedStaff.user_id}
                    </p>
                  </div>
                  <div>
                    <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-400">
                      Updated At
                    </p>
                    <p className="mt-0.5 text-slate-700">
                      {apiSelectedStaff.updated_at
                        ? new Date(apiSelectedStaff.updated_at).toLocaleString('en-IN')
                        : '—'}
                    </p>
                  </div>
                </div>
              )}
              <div className="flex justify-end">
                <button type="button" className={secondary} onClick={() => setModal(null)}>
                  Close
                </button>
              </div>
            </div>
          )}

          {modal === 'api_staff_confirm' && staffEditTarget && (
            <div className="space-y-4 text-xs text-slate-700">
              {staffEditError && (
                <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-red-700">
                  {staffEditError}
                </div>
              )}

              <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4">
                <p className="text-sm font-bold text-slate-900">{staffEditTarget.display_name}</p>
                <p className="text-slate-500">{staffEditTarget.email ?? 'No email on record'}</p>
                <p className="mt-2 text-slate-600">
                  Current Role: <strong>{staffEditTarget.role}</strong> · Status:{' '}
                  <strong>{staffEditTarget.is_active ? 'Active' : 'Inactive'}</strong>
                </p>
              </div>

              {staffEditMode === 'role' ? (
                <Field label="Select New Role">
                  <select
                    className={input}
                    value={staffEditNextRole}
                    disabled={staffEditSubmitting}
                    onChange={e =>
                      setStaffEditNextRole(e.target.value as Exclude<BackendRole, 'Shop Owner'>)
                    }
                  >
                    <option value="Billing Staff">Billing Staff</option>
                    <option value="Viewer">Viewer</option>
                    {authRole === 'Shop Owner' && <option value="Admin">Admin</option>}
                  </select>
                </Field>
              ) : (
                <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-amber-900">
                  {staffEditNextActive
                    ? `Reactivating ${staffEditTarget.display_name} will restore their ${staffEditTarget.role} access to this shop.`
                    : `Deactivating ${staffEditTarget.display_name} will immediately block their access to this shop.`}
                </div>
              )}

              <div className="flex flex-wrap justify-end gap-2">
                <button
                  type="button"
                  className={secondary}
                  disabled={staffEditSubmitting}
                  onClick={() => {
                    setModal(null);
                    setStaffEditTarget(null);
                  }}
                >
                  Cancel
                </button>
                <button
                  type="button"
                  className={staffEditMode === 'status' && !staffEditNextActive ? danger : primary}
                  disabled={
                    staffEditSubmitting ||
                    (staffEditMode === 'role' && staffEditNextRole === staffEditTarget.role)
                  }
                  onClick={() => void handleConfirmStaffEdit()}
                >
                  {staffEditSubmitting
                    ? 'Saving...'
                    : staffEditMode === 'role'
                      ? 'Confirm Role Change'
                      : staffEditNextActive
                        ? 'Confirm Activate'
                        : 'Confirm Deactivate'}
                </button>
              </div>
            </div>
          )}

          {modal === 'api_invite_revoke' && revokeConfirmTarget && (
            <div className="space-y-4 text-xs text-slate-700">
              <div className="rounded-xl border border-red-200 bg-red-50/70 p-4 text-red-900">
                <p className="font-bold">Cancel invitation for {revokeConfirmTarget.invited_name}?</p>
                <p className="mt-1 text-red-800">
                  Email: <strong>{revokeConfirmTarget.invited_email}</strong> · Role:{' '}
                  <strong>{revokeConfirmTarget.role}</strong>
                </p>
                <p className="mt-1">
                  This invitation link will immediately become unusable.
                </p>
              </div>
              <div className="flex flex-wrap justify-end gap-2">
                <button
                  type="button"
                  className={secondary}
                  disabled={revokeInFlightId === revokeConfirmTarget.id}
                  onClick={() => {
                    setModal(null);
                    setRevokeConfirmTarget(null);
                  }}
                >
                  Keep Invitation
                </button>
                <button
                  type="button"
                  className={danger}
                  disabled={revokeInFlightId === revokeConfirmTarget.id}
                  onClick={() => void handleConfirmRevokeInvitation()}
                >
                  {revokeInFlightId === revokeConfirmTarget.id ? 'Cancelling...' : 'Cancel Invitation'}
                </button>
              </div>
            </div>
          )}

          {modal === 'help' && (
            <div className="space-y-4 text-xs leading-relaxed text-slate-600">
              <div className="rounded-2xl border border-blue-200 bg-blue-50/70 p-4 text-blue-900">
                <h4 className="mb-1 text-sm font-bold">Quick Operational Guide</h4>
                <p>AutoParts Pro is tuned for fast barcode counter checkout and automobile spare stock tracking.</p>
              </div>
              <div className="space-y-2">
                <p>
                  <strong className="text-slate-900">1. Instant POS Billing:</strong> Open{' '}
                  <span className="font-semibold text-blue-700">Billing / POS</span>. Scan part barcodes or click from
                  catalogue. Quantity increments automatically. Click <em>Complete Invoice</em> to generate the
                  print-ready tax receipt.
                </p>
                <p>
                  <strong className="text-slate-900">2. Barcode Inward Receiving:</strong> Open{' '}
                  <span className="font-semibold text-blue-700">Barcode Stock Manager</span> to receive incoming
                  shipments with zero clicks using a USB scanner.
                </p>
                <p>
                  <strong className="text-slate-900">3. Switch Role Simulation:</strong> Click the role selector at the
                  top right to try the interface as <em>Billing Staff</em> or <em>Viewer</em>.
                </p>
              </div>
            </div>
          )}

          {modal === 'details' && (
            <div className="space-y-4 text-xs">
              <div>
                <h3 className="text-lg font-bold text-slate-900">{draft.name}</h3>
                <p className="mt-1 text-slate-500">{draft.description}</p>
              </div>
              <div className="divide-y divide-slate-100 rounded-2xl border border-slate-200/80 bg-slate-50/50 p-4">
                {[
                  ['SKU Identifier', draft.sku],
                  ['Barcode', draft.barcode],
                  ['Vehicle Make & Model', `${draft.manufacturer} ${draft.model} (${draft.year})`],
                  ['OEM Part Number', draft.part],
                  ['Brand Manufacturer', draft.brand],
                  ...(admin ? [['Unit Cost', money(draft.cost)]] : []),
                  ['Selling Price', money(draft.price)],
                  ['Current In-Stock', `${draft.stock} units`],
                  ['Minimum Threshold', `${draft.minimum} units`],
                  ['Rack Bin Location', draft.rack],
                ].map(([label, val]) => (
                  <div className="flex justify-between py-2" key={label}>
                    <span className="font-medium text-slate-500">{label}</span>
                    <strong className="font-mono text-slate-900">{val}</strong>
                  </div>
                ))}
              </div>
              {admin && (
                <div className="flex justify-end pt-1">
                  <button type="button" className={primary} onClick={() => setModal('product')}>
                    Edit Part
                  </button>
                </div>
              )}
            </div>
          )}

          {modal === 'api_archive_create' && archiveTarget && admin && (() => {
            const pTotals = apiArchiveTargetReport?.totals;
            const pCounts = apiArchiveTargetReport?.counts;
            const pPeriod = apiArchiveTargetReport?.period;
            const alreadyArchived = Boolean(apiArchiveTargetReport?.existing_archive);

            return (
              <div className="space-y-4 text-xs">
                {apiArchiveTargetLoading && (
                  <div role="status" className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-slate-600">
                    Loading six-month period summary...
                  </div>
                )}

                {apiArchiveTargetError && (
                  <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-red-700">
                    <span>{apiArchiveTargetError}</span>
                    <button
                      type="button"
                      onClick={() => void openApiArchiveCreateModal(archiveTarget)}
                      className="rounded-lg border border-red-200 bg-white px-3 py-1 font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                    >
                      Retry
                    </button>
                  </div>
                )}

                <div className="rounded-2xl border border-slate-200 bg-slate-50 p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-sm font-bold text-slate-900">
                        {pPeriod?.label ?? archiveTarget}
                      </p>
                      {pPeriod && (
                        <p className="mt-0.5 text-slate-500">
                          {dateLabel(pPeriod.start_date)} – {dateLabel(pPeriod.end_date)}
                        </p>
                      )}
                    </div>
                    <Badge tone={alreadyArchived ? 'green' : pPeriod?.is_completed ? 'amber' : 'slate'}>
                      {alreadyArchived ? 'Already Archived' : pPeriod?.is_completed ? 'Completed · Ready' : archiveTarget}
                    </Badge>
                  </div>

                  {pTotals && pCounts && (
                    <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
                      {[
                        ['Opening Units', String(pTotals.opening_units)],
                        ['Incoming Units', `+${pTotals.incoming_units}`],
                        ['Outgoing Units', `−${pTotals.outgoing_units}`],
                        ['Closing Units', String(pTotals.closing_units)],
                        ['Active Invoices', String(pCounts.active_invoices)],
                        ['Returned Invoices', String(pCounts.returned_invoices)],
                        ['Purchases', money(Number(pTotals.purchase_total))],
                        ['Net Sales', money(Number(pTotals.net_sales))],
                      ].map(([k, v]) => (
                        <div key={k} className="rounded-xl border border-slate-200/80 bg-white p-2.5">
                          <p className="text-[10px] font-semibold uppercase text-slate-500">{k}</p>
                          <p className="mt-0.5 font-mono text-sm font-bold text-slate-900">{v}</p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>

                <div className="rounded-xl border border-blue-200 bg-blue-50/70 p-3.5 leading-relaxed text-blue-900">
                  <strong>Non-Destructive Archival Guarantee:</strong> Creating this archive records a read-only six-month snapshot in the backend database and preserves all original invoices, purchases, and stock movements intact. No historical records are deleted.
                </div>

                <Field label="Archive Review Notes (Optional)">
                  <input
                    className={input}
                    maxLength={255}
                    disabled={apiArchiveSubmitting}
                    placeholder="e.g., Verified H1 closing balances"
                    value={archiveNotes}
                    onChange={e => setArchiveNotes(e.target.value)}
                  />
                </Field>

                <label className="flex cursor-pointer items-start gap-2.5 rounded-xl border border-slate-200 bg-white p-3">
                  <input
                    type="checkbox"
                    disabled={apiArchiveSubmitting}
                    className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600"
                    checked={archiveConfirmed}
                    onChange={e => setArchiveConfirmed(e.target.checked)}
                  />
                  <span className="text-xs font-medium leading-snug text-slate-700">
                    I have reviewed the six-month summary and confirm archiving this completed period. All underlying invoices, purchases, and movements will remain accessible.
                  </span>
                </label>

                {apiArchiveCreateError && (
                  <div
                    role="alert"
                    className={`rounded-xl border px-3 py-2.5 text-xs font-medium ${
                      apiArchiveCreateAmbiguous
                        ? 'border-amber-200 bg-amber-50 text-amber-900'
                        : 'border-red-200 bg-red-50 text-red-700'
                    }`}
                  >
                    {apiArchiveCreateError}
                  </div>
                )}

                <div className="flex justify-end gap-2 border-t border-slate-100 pt-3">
                  <button
                    type="button"
                    disabled={apiArchiveSubmitting}
                    className={secondary}
                    onClick={() => setModal(null)}
                  >
                    Cancel
                  </button>
                  <button
                    type="button"
                    className={primary}
                    disabled={apiArchiveSubmitting || alreadyArchived}
                    onClick={() => void submitApiArchive()}
                  >
                    <Icon name="check" className="h-4 w-4" />
                    {apiArchiveSubmitting ? 'Archiving...' : 'Confirm Archive'}
                  </button>
                </div>
              </div>
            );
          })()}

          {modal === 'api_archive_view' && (
            <div className="space-y-4 text-xs">
              {apiArchiveDetailLoading && (
                <div role="status" className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-slate-600">
                  Loading archive details...
                </div>
              )}

              {apiArchiveDetailError && (
                <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-red-700">
                  <span>{apiArchiveDetailError}</span>
                  {apiSelectedArchive && (
                    <button
                      type="button"
                      onClick={() => void openApiArchiveDetail(apiSelectedArchive.id, apiSelectedArchive)}
                      className="rounded-lg border border-red-200 bg-white px-3 py-1 font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                    >
                      Retry
                    </button>
                  )}
                </div>
              )}

              {apiArchiveDownloadError && (
                <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-2.5 text-red-700">
                  {apiArchiveDownloadError}
                </div>
              )}

              {apiSelectedArchive && (
                <>
                  <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div>
                        <h3 className="text-base font-extrabold text-slate-900">{apiSelectedArchive.period_label}</h3>
                        <p className="mt-0.5 text-slate-500">
                          {apiSelectedArchive.start_date ? dateLabel(apiSelectedArchive.start_date) : '—'} –{' '}
                          {apiSelectedArchive.end_date ? dateLabel(apiSelectedArchive.end_date) : '—'} · Archive Code:{' '}
                          <span className="font-mono font-semibold text-slate-700">{apiSelectedArchive.archive_code}</span>
                        </p>
                        <p className="mt-0.5 text-slate-500">
                          Archived {apiSelectedArchive.archived_at ? dateLabel(apiSelectedArchive.archived_at) : '—'} by{' '}
                          {apiSelectedArchive.archived_by_role}
                        </p>
                        {apiSelectedArchive.notes && (
                          <p className="mt-1 font-medium text-slate-700">Notes: {apiSelectedArchive.notes}</p>
                        )}
                      </div>
                      <Badge tone="green">Archived Data · Read-Only</Badge>
                    </div>
                  </div>

                  <div className="rounded-xl border border-slate-200/90 bg-white p-3.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
                      Archived Sales &amp; Purchase Summary
                    </p>
                    <div className="mt-2.5 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                      {[
                        ['Archived Net Sales', money(Number(apiSelectedArchive.totals.net_sales))],
                        ['Archived Purchases', money(Number(apiSelectedArchive.totals.purchase_total))],
                        ['Known Gross Profit', money(Number(apiSelectedArchive.totals.known_gross_profit))],
                        ['Returns Excluded', money(Number(apiSelectedArchive.totals.returns_total))],
                        ['Active Invoices', String(apiSelectedArchive.record_counts.active_invoices)],
                        ['Purchases Retained', String(apiSelectedArchive.record_counts.purchases)],
                        ['Movements Retained', String(apiSelectedArchive.record_counts.movements)],
                        ['Closing Valuation', money(Number(apiSelectedArchive.totals.closing_valuation))],
                      ].map(([k, v]) => (
                        <div key={k} className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-2.5">
                          <p className="text-[10px] font-semibold uppercase text-slate-500">{k}</p>
                          <p className="mt-0.5 font-mono text-sm font-bold text-slate-900 tabular-nums">{v}</p>
                        </div>
                      ))}
                    </div>
                  </div>

                  {apiSelectedArchive.product_snapshot && apiSelectedArchive.product_snapshot.length > 0 && (
                    <div className="overflow-hidden rounded-xl border border-slate-200">
                      <div className="border-b border-slate-100 bg-slate-50 px-3 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-500">
                        Archived Product Stock Reconciliation ({apiSelectedArchive.product_snapshot.length} parts)
                      </div>
                      <div className="max-h-48 overflow-y-auto bg-white">
                        <table className="w-full text-left text-[11px]">
                          <thead className="bg-slate-50/80 font-semibold uppercase text-slate-500">
                            <tr>
                              <th className="px-3 py-2">Product Snapshot</th>
                              <th className="px-3 py-2 text-right">Open</th>
                              <th className="px-3 py-2 text-right">In</th>
                              <th className="px-3 py-2 text-right">Out</th>
                              <th className="px-3 py-2 text-right">Close</th>
                              <th className="px-3 py-2 text-right">Closing Val</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {apiSelectedArchive.product_snapshot.map(item => (
                              <tr key={item.product_id}>
                                <td className="px-3 py-2 font-semibold text-slate-800">{item.name}</td>
                                <td className="px-3 py-2 text-right font-mono tabular-nums">{item.opening_stock}</td>
                                <td className="px-3 py-2 text-right font-mono text-emerald-700 tabular-nums">+{item.incoming_total}</td>
                                <td className="px-3 py-2 text-right font-mono text-rose-700 tabular-nums">-{item.outgoing_total}</td>
                                <td className="px-3 py-2 text-right font-mono font-bold tabular-nums">{item.closing_stock}</td>
                                <td className="px-3 py-2 text-right font-mono tabular-nums">{money(Number(item.closing_valuation))}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-3">
                <div>
                  {apiSelectedArchive && (
                    <button
                      type="button"
                      disabled={apiArchiveDownloadingId !== null}
                      className={primary}
                      onClick={() => void handleArchiveBackupDownload(apiSelectedArchive.id, apiSelectedArchive.archive_code)}
                    >
                      <Icon name="download" className="h-4 w-4" />
                      {apiArchiveDownloadingId === apiSelectedArchive.id ? 'Downloading...' : 'Download JSON Backup'}
                    </button>
                  )}
                </div>
                <button type="button" className={secondary} onClick={() => setModal(null)}>
                  Close
                </button>
              </div>
            </div>
          )}

          {modal === 'api_activity_details' && (
            <div className="space-y-4 text-xs">
              {apiActivityDetailLoading && (
                <div role="status" className="rounded-xl border border-slate-200 bg-slate-50 px-4 py-3 text-slate-600">
                  Loading activity details...
                </div>
              )}

              {apiActivityDetailError && (
                <div role="alert" className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-red-700">
                  <span>{apiActivityDetailError}</span>
                  {apiSelectedActivity && (
                    <button
                      type="button"
                      onClick={() => void openApiActivityDetail(apiSelectedActivity.id, apiSelectedActivity)}
                      className="rounded-lg border border-red-200 bg-white px-3 py-1 font-semibold text-red-700 hover:bg-red-100 cursor-pointer"
                    >
                      Retry
                    </button>
                  )}
                </div>
              )}

              {apiSelectedActivity && (
                <>
                  <div className="flex flex-wrap items-start justify-between gap-2 rounded-xl border border-slate-200 bg-slate-50 p-3.5">
                    <div>
                      <p className="font-mono text-sm font-bold text-slate-900">
                        LOG-{apiSelectedActivity.id} · {apiSelectedActivity.event_type}
                      </p>
                      <p className="mt-0.5 text-slate-500">
                        {apiSelectedActivity.occurred_at
                          ? new Date(apiSelectedActivity.occurred_at).toLocaleString('en-IN', {
                              dateStyle: 'medium',
                              timeStyle: 'medium',
                            })
                          : '—'}
                      </p>
                    </div>
                    <Badge tone="slate">{apiSelectedActivity.entity_type}</Badge>
                  </div>

                  <div className="rounded-xl border border-slate-200/90 bg-white p-3.5">
                    <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Summary</p>
                    <p className="mt-1 text-sm font-semibold text-slate-900">{apiSelectedActivity.summary}</p>
                  </div>

                  <div className="divide-y divide-slate-100 rounded-xl border border-slate-200/90 bg-white px-3.5">
                    {[
                      ['Actor Role', apiSelectedActivity.actor_role],
                      ['Actor User ID', apiSelectedActivity.actor_user_id !== null ? String(apiSelectedActivity.actor_user_id) : 'System'],
                      ['Entity Type', apiSelectedActivity.entity_type],
                      ['Entity Label', apiSelectedActivity.entity_label || '—'],
                      ['Entity ID', apiSelectedActivity.entity_id !== null ? String(apiSelectedActivity.entity_id) : '—'],
                    ].map(([k, v]) => (
                      <div key={k} className="flex items-center justify-between gap-3 py-2.5">
                        <span className="font-medium text-slate-500">{k}</span>
                        <strong className="font-mono text-slate-900">{v}</strong>
                      </div>
                    ))}
                  </div>

                  {apiSelectedActivity.details && Object.keys(apiSelectedActivity.details).length > 0 && (
                    <div className="rounded-xl border border-slate-200/90 bg-slate-50/70 p-3.5">
                      <p className="text-[10px] font-bold uppercase tracking-wider text-slate-500">Metadata</p>
                      <pre className="mt-1.5 max-h-48 overflow-auto font-mono text-[11px] text-slate-700">
                        {JSON.stringify(apiSelectedActivity.details, null, 2)}
                      </pre>
                    </div>
                  )}
                </>
              )}

              <div className="flex justify-end pt-1">
                <button type="button" className={secondary} onClick={() => setModal(null)}>
                  Close
                </button>
              </div>
            </div>
          )}
        </Modal>
      )}

      {paymentModalCustomer && (
        <RecordCustomerPaymentModal
          userId={String(authUser?.id ?? '')}
          shopId={String(authShop?.id ?? '')}
          customer={paymentModalCustomer}
          ambiguousAttempt={
            authUser?.id && authShop?.id
              ? ambiguousPaymentAttempts[
                  getPaymentAttemptScopeKey(authUser.id, authShop.id, paymentModalCustomer.id)
                ] ?? null
              : null
          }
          storageBlockedError={paymentStorageError}
          onAmbiguousAttemptChange={attempt => {
            if (!authUser?.id || !authShop?.id) {
              return { ok: false, error: 'Authenticated user or shop is not established.' };
            }
            const scopeKey = getPaymentAttemptScopeKey(
              authUser.id,
              authShop.id,
              paymentModalCustomer.id
            );
            if (!attempt) {
              const removed = removeScopedPendingPaymentAttempt(
                authUser.id,
                authShop.id,
                paymentModalCustomer.id
              );
              setAmbiguousPaymentAttempts(prev => {
                if (!(scopeKey in prev)) return prev;
                const next = { ...prev };
                delete next[scopeKey];
                return next;
              });
              return removed;
            }
            const saved = saveScopedPendingPaymentAttempt(attempt);
            if (!saved.ok) {
              setPaymentStorageError(saved.error);
              return saved;
            }
            setPaymentStorageError(null);
            setAmbiguousPaymentAttempts(prev => ({ ...prev, [scopeKey]: attempt }));
            return saved;
          }}
          onClose={() => setPaymentModalCustomer(null)}
          onOpenReceipt={(payment, remainingBalance) => {
            const paidCust = paymentModalCustomer;
            setPaymentModalCustomer(null);
            setPaymentReceipt({
              payment,
              customer: { name: paidCust.name, phone: paidCust.phone },
              remainingBalance,
            });
          }}
          onConflictRefresh={() => {
            const cid = Number(paymentModalCustomer.id);
            if (Number.isInteger(cid) && cid > 0) {
              if (modal === 'ledger' && Number(contact.id) === cid) {
                void loadCustomerLedgerInvoices(cid);
                if (admin || canBill) {
                  void loadCustomerPayments(cid, 1);
                }
              }
              if (page === 'Customers') void loadApiCustomers();
              if (page === 'Invoices') void loadApiInvoices();
            }
          }}
          onSuccess={res => {
            const paidCust = paymentModalCustomer;
            const newBalanceNum = Number(res.customer_balance) || 0;
            setPaymentModalCustomer(null);
            setApiCustomers(prev =>
              prev.map(c => (c.id === paidCust.id ? { ...c, balance: newBalanceNum } : c))
            );
            if (modal === 'ledger' && contact.id === paidCust.id) {
              setContact(prev => ({ ...prev, balance: newBalanceNum }));
              void loadCustomerLedgerInvoices(Number(paidCust.id));
              if (admin || canBill) {
                void loadCustomerPayments(Number(paidCust.id), 1);
              }
            }
            if (page === 'Customers') void loadApiCustomers();
            if (page === 'Invoices') void loadApiInvoices();
            const uiPayment = mapCustomerPaymentDtoToUi(res.payment);
            setPaymentReceipt({
              payment: uiPayment,
              customer: { name: paidCust.name, phone: paidCust.phone },
              remainingBalance: res.customer_balance,
            });
            notify(`Payment ${uiPayment.paymentNumber} recorded!`);
          }}
        />
      )}

      {paymentReceipt && (
        <CustomerPaymentReceiptModal
          payment={paymentReceipt.payment}
          customer={paymentReceipt.customer}
          remainingBalance={paymentReceipt.remainingBalance}
          shopInfo={shopProfile ?? activeShopName}
          onClose={() => setPaymentReceipt(null)}
          onPrintBlocked={() => notify('Popup blocked — please allow popups to print receipt.')}
        />
      )}

      {lastCombinedCheckoutResult && (
        <CombinedCheckoutReceiptModal
          result={lastCombinedCheckoutResult}
          shopInfo={shopProfile ?? activeShopName}
          onClose={() => setLastCombinedCheckoutResult(null)}
          onPrintBlocked={() => notify('Popup blocked — please allow popups to print receipt.')}
        />
      )}
    </div>
  );
}