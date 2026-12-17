import type { Contact, Product } from '../types';
import type {
  CombinedCheckoutOldAllocationRequest,
  CombinedCheckoutRequest,
  CombinedCheckoutResponse,
  ContactDto,
  CreateContactRequest,
  CreateCustomerPaymentAllocationRequest,
  CreateCustomerPaymentRequest,
  CreateInvoiceRequest,
  CreateInvoiceReturnRequest,
  CreateProductRequest,
  CreatePurchaseRequest,
  CreateStockAdjustmentRequest,
  CustomerPaymentDto,
  InventoryItemDto,
  InvoiceDto,
  InvoicePaymentMethod,
  InvoicePaymentStatus,
  InvoiceReturnDto,
  InvoiceReturnStatus,
  MovementKind,
  PaginatedResponse,
  PaymentCollectionMethod,
  ProductDto,
  PurchaseDto,
  ReportExportType,
  StockMovementDto,
  StockStatus,
  UpdateContactRequest,
  UpdateProductRequest,
  UpdatedPaymentInvoiceDto,
} from '../types/api';

export function mapProductDtoToUi(dto: ProductDto): Product {
  return {
    id: String(dto.id),
    name: dto.name,
    sku: dto.sku,
    barcode: dto.barcode,
    brand: dto.brand,
    category: dto.category,
    manufacturer: dto.vehicle_make,
    model: dto.vehicle_model,
    year: dto.vehicle_year,
    variant: dto.vehicle_variant,
    part: dto.part_number,
    cost: dto.cost_price !== undefined ? Number(dto.cost_price) : 0,
    price: Number(dto.selling_price),
    stock: dto.stock,
    minimum: dto.min_stock,
    rack: dto.rack_location,
    description: dto.description ?? '',
    image: dto.image_url ?? '',
    active: dto.is_active,
  };
}

export function mapUiDraftToCreateProduct(draft: Product): CreateProductRequest {
  return {
    name: draft.name.trim(),
    sku: draft.sku.trim(),
    barcode: draft.barcode.trim(),
    brand: draft.brand.trim(),
    category: draft.category.trim(),
    vehicle_make: draft.manufacturer.trim(),
    vehicle_model: draft.model.trim(),
    vehicle_year: draft.year.trim(),
    vehicle_variant: draft.variant.trim(),
    part_number: draft.part.trim(),
    cost_price: Number.isFinite(draft.cost) ? draft.cost.toFixed(2) : '0.00',
    selling_price: Number.isFinite(draft.price) ? draft.price.toFixed(2) : '0.00',
    stock: Math.trunc(draft.stock || 0),
    min_stock: Math.trunc(draft.minimum || 0),
    rack_location: draft.rack.trim(),
    description: draft.description.trim() || null,
    image_url: draft.image.trim() || null,
  };
}

export function mapUiDraftToUpdateProduct(draft: Product): UpdateProductRequest {
  return {
    name: draft.name.trim(),
    sku: draft.sku.trim(),
    barcode: draft.barcode.trim(),
    brand: draft.brand.trim(),
    category: draft.category.trim(),
    vehicle_make: draft.manufacturer.trim(),
    vehicle_model: draft.model.trim(),
    vehicle_year: draft.year.trim(),
    vehicle_variant: draft.variant.trim(),
    part_number: draft.part.trim(),
    cost_price: Number.isFinite(draft.cost) ? draft.cost.toFixed(2) : '0.00',
    selling_price: Number.isFinite(draft.price) ? draft.price.toFixed(2) : '0.00',
    min_stock: Math.trunc(draft.minimum || 0),
    rack_location: draft.rack.trim(),
    description: draft.description.trim() || null,
    image_url: draft.image.trim() || null,
  };
}

export function mapStockFilterToApi(
  stockFilter: string
): '' | 'all' | 'in' | 'low' | 'out' {
  if (stockFilter === 'Low stock') return 'low';
  if (stockFilter === 'Out of stock') return 'out';
  if (stockFilter === 'In stock') return 'in';
  return '';
}

export function validateShopProfileForm(input: {
  name: string;
  gstin: string;
  phone: string;
  address: string;
  maxBillingStaffDiscountPercent?: string;
}): string | null {
  const cleanName = input.name.trim();
  if (cleanName.length < 2 || cleanName.length > 150) {
    return 'Shop name must be between 2 and 150 characters.';
  }
  if (input.gstin.trim().length > 20) {
    return 'GSTIN must not exceed 20 characters.';
  }
  if (input.phone.trim().length > 30) {
    return 'Phone must not exceed 30 characters.';
  }
  if (input.address.trim().length > 255) {
    return 'Address must not exceed 255 characters.';
  }
  if (input.maxBillingStaffDiscountPercent !== undefined) {
    const raw = input.maxBillingStaffDiscountPercent.trim();
    const parsed = Number(raw);
    if (!raw || !Number.isFinite(parsed) || parsed < 0 || parsed > 100) {
      return 'Maximum Billing Staff Discount (%) must be a number between 0 and 100.';
    }
    if (Math.round(parsed * 100) !== parsed * 100) {
      return 'Maximum Billing Staff Discount (%) must have at most 2 decimal places.';
    }
  }
  return null;
}

export interface CatalogueFilterOptions {
  categories: string[];
  manufacturers: string[];
  fitmentSuggestions: string[];
}

export function extractCatalogueFilterOptions(
  items: Pick<ProductDto, 'category' | 'vehicle_make' | 'vehicle_model' | 'vehicle_year' | 'vehicle_variant'>[]
): CatalogueFilterOptions {
  const categories = new Set<string>();
  const manufacturers = new Set<string>();
  const fitmentSuggestions = new Set<string>();
  for (const item of items) {
    const cat = item.category?.trim();
    if (cat) categories.add(cat);
    const make = item.vehicle_make?.trim();
    if (make) manufacturers.add(make);
    for (const part of [item.vehicle_model, item.vehicle_year, item.vehicle_variant]) {
      const clean = part?.trim();
      if (clean) fitmentSuggestions.add(clean);
    }
  }
  return {
    categories: Array.from(categories).sort((a, b) => a.localeCompare(b)),
    manufacturers: Array.from(manufacturers).sort((a, b) => a.localeCompare(b)),
    fitmentSuggestions: Array.from(fitmentSuggestions).sort((a, b) => a.localeCompare(b)),
  };
}

export async function fetchBoundedCatalogueOptions(
  fetchPage: (page: number, perPage: number) => Promise<PaginatedResponse<ProductDto>>,
  maxPages = 5
): Promise<CatalogueFilterOptions> {
  const collected: ProductDto[] = [];
  for (let page = 1; page <= maxPages; page += 1) {
    const res = await fetchPage(page, 100);
    collected.push(...res.items);
    if (res.pagination.pages <= page || res.items.length === 0) {
      break;
    }
  }
  return extractCatalogueFilterOptions(collected);
}

export type UiContact = Contact & { isActive: boolean };

export function mapContactDtoToUi(dto: ContactDto): UiContact {
  return {
    id: String(dto.id),
    name: dto.name,
    phone: dto.phone,
    email: dto.email ?? '',
    address: dto.address ?? '',
    gst: dto.gstin ?? '',
    balance: Number(dto.balance),
    isActive: dto.is_active,
  };
}

export function mapUiContactToCreateRequest(draft: Contact): CreateContactRequest {
  return {
    name: draft.name.trim(),
    phone: draft.phone.trim(),
    email: draft.email.trim() || undefined,
    address: draft.address.trim() || undefined,
    gstin: draft.gst.trim() || undefined,
  };
}

export function mapUiContactToUpdateRequest(draft: Contact): UpdateContactRequest {
  return {
    name: draft.name.trim(),
    phone: draft.phone.trim(),
    email: draft.email.trim(),
    address: draft.address.trim(),
    gstin: draft.gst.trim(),
  };
}

export function validateContactForm(
  draft: Pick<Contact, 'name' | 'phone' | 'email' | 'gst'>
): string | null {
  const cleanName = draft.name.trim();
  if (!cleanName || cleanName.length > 150) {
    return 'Name is required and must not exceed 150 characters.';
  }
  const cleanPhone = draft.phone.trim();
  if (!cleanPhone || cleanPhone.length > 30) {
    return 'Phone is required and must not exceed 30 characters.';
  }
  const cleanEmail = draft.email.trim();
  if (cleanEmail) {
    if (cleanEmail.length > 150 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(cleanEmail)) {
      return 'Please enter a valid email address (max 150 characters).';
    }
  }
  if (draft.gst.trim().length > 20) {
    return 'GSTIN must not exceed 20 characters.';
  }
  return null;
}

export type UiInventoryItem = Product & {
  stockStatus: StockStatus;
  stockValue?: number;
};

export interface UiStockMovement {
  id: string;
  movementCode: string;
  productId: string;
  product: string;
  quantity: number;
  movementKind: MovementKind;
  reason: string;
  referenceType: string | null;
  referenceId: number | null;
  actorRole: string;
  date: string;
}

export function mapInventoryItemDtoToUi(dto: InventoryItemDto): UiInventoryItem {
  return {
    ...mapProductDtoToUi(dto),
    stockStatus: dto.stock_status,
    stockValue: dto.stock_value !== undefined ? Number(dto.stock_value) : undefined,
  };
}

export function mapStockMovementDtoToUi(dto: StockMovementDto): UiStockMovement {
  return {
    id: String(dto.id),
    movementCode: dto.movement_code,
    productId: String(dto.product_id),
    product: dto.product_name,
    quantity: dto.quantity,
    movementKind: dto.movement_kind,
    reason: dto.reason,
    referenceType: dto.reference_type,
    referenceId: dto.reference_id,
    actorRole: dto.actor_role,
    date: dto.occurred_at ?? '',
  };
}

export function validateStockAdjustmentInput(input: {
  productId: number;
  quantity: number;
  reason: string;
}): { payload: CreateStockAdjustmentRequest } | { error: string } {
  if (!Number.isInteger(input.productId) || input.productId < 1) {
    return { error: 'Please select a valid spare part.' };
  }
  if (!Number.isInteger(input.quantity) || input.quantity === 0) {
    return { error: 'Quantity must be a non-zero integer.' };
  }
  const cleanReason = input.reason.trim();
  if (!cleanReason) {
    return { error: 'Adjustment reason is required.' };
  }
  if (cleanReason.length > 255) {
    return { error: 'Adjustment reason must not exceed 255 characters.' };
  }
  return {
    payload: {
      product_id: input.productId,
      quantity: input.quantity,
      reason: cleanReason,
    },
  };
}

const MOVEMENT_KIND_META: Record<MovementKind, { label: string; tone: string }> = {
  purchase: { label: 'Purchase', tone: 'blue' },
  return: { label: 'Return', tone: 'green' },
  restock: { label: 'Barcode Intake', tone: 'green' },
  sale: { label: 'Sale', tone: 'slate' },
  adjustment_in: { label: 'Stock In', tone: 'blue' },
  adjustment_out: { label: 'Adjustment Out', tone: 'amber' },
  initial: { label: 'Initial Stock', tone: 'slate' },
};

export function formatMovementKindMeta(kind: MovementKind): { label: string; tone: string } {
  return MOVEMENT_KIND_META[kind] ?? { label: 'Update', tone: 'slate' };
}

export function buildAdjustPartPool(
  searchResults: Product[],
  selectedFound: Product | null,
  searchQuery: string
): Product[] {
  if (searchQuery.trim()) {
    return searchResults;
  }
  if (selectedFound && !searchResults.some(item => item.id === selectedFound.id)) {
    return [selectedFound, ...searchResults];
  }
  return searchResults;
}

export interface UiPurchaseItem {
  id: string;
  productId: string;
  productName: string;
  unitCost: number;
  quantity: number;
  lineTotal: number;
}

export interface UiPurchase {
  id: string;
  purchaseNumber: string;
  supplierId: string | null;
  supplierName: string;
  purchasedAt: string;
  totalAmount: number;
  itemCount: number;
  totalUnits: number;
  items: UiPurchaseItem[];
}

export interface PurchaseDraftLine {
  productId: string;
  quantity: number;
}

export function mapPurchaseDtoToUi(dto: PurchaseDto): UiPurchase {
  const items: UiPurchaseItem[] = dto.items.map(item => ({
    id: String(item.id),
    productId: String(item.product_id),
    productName: item.product_name,
    unitCost: Number(item.unit_cost),
    quantity: item.quantity,
    lineTotal: Number(item.line_total),
  }));
  return {
    id: String(dto.id),
    purchaseNumber: dto.purchase_number,
    supplierId: dto.supplier_id !== null ? String(dto.supplier_id) : null,
    supplierName: dto.supplier_name,
    purchasedAt: dto.purchased_at ?? dto.created_at ?? '',
    totalAmount: Number(dto.total_amount),
    itemCount: items.length,
    totalUnits: items.reduce((sum, item) => sum + item.quantity, 0),
    items,
  };
}

export function buildCreatePurchaseRequest(input: {
  supplierId: string;
  lines: PurchaseDraftLine[];
}): { payload: CreatePurchaseRequest } | { error: string } {
  const supplierId = Number(input.supplierId);
  if (!input.supplierId.trim() || !Number.isInteger(supplierId) || supplierId < 1) {
    return { error: 'Please select an active supplier.' };
  }
  if (!input.lines.length) {
    return { error: 'Add at least one spare part to record a purchase.' };
  }

  const seenProducts = new Set<number>();
  const items: CreatePurchaseRequest['items'] = [];
  for (const line of input.lines) {
    const productId = Number(line.productId);
    if (!line.productId.trim() || !Number.isInteger(productId) || productId < 1) {
      return { error: 'Each purchase line must select a valid spare part.' };
    }
    if (seenProducts.has(productId)) {
      return { error: 'Duplicate product lines are not allowed. Combine quantities on one line.' };
    }
    if (!Number.isInteger(line.quantity) || line.quantity < 1) {
      return { error: 'Each purchase line quantity must be a positive integer.' };
    }
    seenProducts.add(productId);
    items.push({ product_id: productId, quantity: line.quantity });
  }

  return {
    payload: {
      supplier_id: supplierId,
      items,
    },
  };
}

export function mergeSelectedOption<T extends { id: string }>(
  options: T[],
  selectedItems: Array<T | null | undefined>
): T[] {
  const seen = new Set<string>();
  const merged: T[] = [];
  for (const item of selectedItems) {
    if (item && !seen.has(item.id)) {
      seen.add(item.id);
      merged.push(item);
    }
  }
  for (const item of options) {
    if (!seen.has(item.id)) {
      seen.add(item.id);
      merged.push(item);
    }
  }
  return merged;
}

export function mergeUniqueById<T extends { id: string }>(existing: T[], incoming: T[]): T[] {
  const seen = new Set(existing.map(item => item.id));
  const next = [...existing];
  for (const item of incoming) {
    if (!seen.has(item.id)) {
      seen.add(item.id);
      next.push(item);
    }
  }
  return next;
}

export interface UiInvoiceItem {
  id: string;
  productId: string;
  productName: string;
  sku: string;
  unitPrice: string;
  quantity: number;
  lineTotal: string;
  costPriceSnapshot?: string | null;
}

export interface UiInvoice {
  id: string;
  invoiceNumber: string;
  customerId: string | null;
  customerName: string;
  customerPhone: string;
  issuedAt: string;
  subtotal: string;
  discountAmount: string;
  taxAmount: string;
  totalAmount: string;
  paidAmount: string;
  balanceDue: string;
  paymentMethod: InvoicePaymentMethod;
  paymentStatus: InvoicePaymentStatus;
  returnStatus: InvoiceReturnStatus;
  createdByUserId: string | null;
  totalUnits: number;
  items: UiInvoiceItem[];
}

export function mapInvoiceDtoToUi(dto: InvoiceDto): UiInvoice {
  const items: UiInvoiceItem[] = dto.items.map(item => {
    const mapped: UiInvoiceItem = {
      id: String(item.id),
      productId: String(item.product_id),
      productName: item.product_name,
      sku: item.sku,
      unitPrice: item.unit_price,
      quantity: item.quantity,
      lineTotal: item.line_total,
    };
    if (item.cost_price_snapshot !== undefined) {
      mapped.costPriceSnapshot = item.cost_price_snapshot;
    }
    return mapped;
  });

  return {
    id: String(dto.id),
    invoiceNumber: dto.invoice_number,
    customerId: dto.customer_id !== null ? String(dto.customer_id) : null,
    customerName: dto.customer_name,
    customerPhone: dto.customer_phone,
    issuedAt: dto.issued_at ?? dto.created_at ?? '',
    subtotal: dto.subtotal,
    discountAmount: dto.discount_amount,
    taxAmount: dto.tax_amount,
    totalAmount: dto.total_amount,
    paidAmount: dto.paid_amount,
    balanceDue: dto.balance_due,
    paymentMethod: dto.payment_method,
    paymentStatus: dto.payment_status,
    returnStatus: dto.return_status,
    createdByUserId: dto.created_by_user_id !== null ? String(dto.created_by_user_id) : null,
    totalUnits: items.reduce((sum, item) => sum + item.quantity, 0),
    items,
  };
}

const VALID_INVOICE_METHODS: ReadonlySet<string> = new Set(['Cash', 'UPI', 'Card', 'Credit']);

export function buildCreateInvoiceRequest(input: {
  customerId?: string | null;
  customerName?: string;
  customerPhone?: string;
  discountPercent?: number;
  paymentMethod: string;
  paidAmountInput?: string;
  items: Array<{ productId: string; quantity: number }>;
  maxDiscountPercent?: number;
}): { payload: CreateInvoiceRequest } | { error: string } {
  if (!input.items.length) {
    return { error: 'Add at least one spare part to create an invoice.' };
  }

  const seenProducts = new Set<number>();
  const items: CreateInvoiceRequest['items'] = [];
  for (const line of input.items) {
    const productId = Number(line.productId);
    if (!line.productId.trim() || !Number.isInteger(productId) || productId < 1) {
      return { error: 'Each invoice item must reference a valid spare part.' };
    }
    if (seenProducts.has(productId)) {
      return { error: 'Duplicate products are not allowed in the same invoice.' };
    }
    if (!Number.isInteger(line.quantity) || line.quantity < 1) {
      return { error: 'Each invoice item quantity must be a positive integer.' };
    }
    seenProducts.add(productId);
    items.push({ product_id: productId, quantity: line.quantity });
  }

  const cleanMethod = input.paymentMethod.trim();
  if (!VALID_INVOICE_METHODS.has(cleanMethod)) {
    return { error: 'Payment method must be Cash, UPI, Card, or Credit.' };
  }
  const paymentMethod = cleanMethod as InvoicePaymentMethod;

  const rawDiscount = input.discountPercent ?? 0;
  const maxDiscount = input.maxDiscountPercent ?? 100;
  if (!Number.isFinite(rawDiscount) || rawDiscount < 0 || rawDiscount > 100) {
    return { error: 'Discount percentage must be between 0 and 100.' };
  }
  if (rawDiscount > maxDiscount) {
    return { error: `Discount cannot exceed ${maxDiscount}%.` };
  }

  const payload: CreateInvoiceRequest = {
    discount_percent: rawDiscount,
    payment_method: paymentMethod,
    items,
  };

  const rawCustomerId = input.customerId?.trim() ?? '';
  if (rawCustomerId) {
    const parsedCustomerId = Number(rawCustomerId);
    if (!Number.isInteger(parsedCustomerId) || parsedCustomerId < 1) {
      return { error: 'Selected customer ID is invalid.' };
    }
    payload.customer_id = parsedCustomerId;
  } else {
    const cleanName = (input.customerName ?? '').trim();
    const cleanPhone = (input.customerPhone ?? '').trim();
    if (cleanName.length > 150) {
      return { error: 'Customer name must not exceed 150 characters.' };
    }
    if (cleanPhone.length > 30) {
      return { error: 'Customer phone must not exceed 30 characters.' };
    }
    payload.customer_id = null;
    payload.customer_name = cleanName || 'Walk-in Customer';
    payload.customer_phone = cleanPhone;
  }

  const rawPaid = (input.paidAmountInput ?? '').trim();
  if (paymentMethod === 'Credit') {
    if (rawPaid !== '') {
      if (!/^\d+(\.\d{1,2})?$/.test(rawPaid) || Number(rawPaid) !== 0) {
        return { error: 'Credit invoices must have paid amount equal to 0.' };
      }
    }
    payload.paid_amount = '0.00';
  } else if (rawPaid !== '') {
    if (!/^\d+(\.\d{1,2})?$/.test(rawPaid)) {
      return { error: 'Paid amount must be a non-negative amount with at most 2 decimal places.' };
    }
    payload.paid_amount = Number(rawPaid).toFixed(2);
  }

  return { payload };
}

export interface UiInvoiceReturnItem {
  id: string;
  invoiceItemId: string;
  productId: string;
  quantity: number;
  refundAmount: string;
}

export interface UiInvoiceReturn {
  id: string;
  invoiceId: string;
  invoiceNumber: string;
  customerName: string;
  returnType: 'full' | 'partial';
  processedByUserId: string | null;
  refundAmount: string;
  balanceAdjusted: string;
  returnedAt: string;
  notes: string;
  totalUnits: number;
  items: UiInvoiceReturnItem[];
}

export function mapInvoiceReturnDtoToUi(dto: InvoiceReturnDto): UiInvoiceReturn {
  const items: UiInvoiceReturnItem[] = dto.items.map(item => ({
    id: String(item.id),
    invoiceItemId: String(item.invoice_item_id),
    productId: String(item.product_id),
    quantity: item.quantity,
    refundAmount: item.refund_amount,
  }));

  return {
    id: String(dto.id),
    invoiceId: String(dto.invoice_id),
    invoiceNumber: dto.invoice_number ?? `#${dto.invoice_id}`,
    customerName: dto.customer_name ?? 'Walk-in Customer',
    returnType: dto.return_type,
    processedByUserId: dto.processed_by_user_id !== null ? String(dto.processed_by_user_id) : null,
    refundAmount: dto.refund_amount,
    balanceAdjusted: dto.balance_adjusted,
    returnedAt: dto.returned_at ?? '',
    notes: dto.notes ?? '',
    totalUnits: items.reduce((sum, item) => sum + item.quantity, 0),
    items,
  };
}

export function computeAlreadyReturnedByItem(existingReturns: UiInvoiceReturn[]): Record<string, number> {
  const returnedMap: Record<string, number> = {};
  for (const ret of existingReturns) {
    for (const item of ret.items) {
      returnedMap[item.invoiceItemId] = (returnedMap[item.invoiceItemId] ?? 0) + item.quantity;
    }
  }
  return returnedMap;
}

export function computeRemainingReturnQuantities(
  invoice: UiInvoice,
  existingReturns: UiInvoiceReturn[]
): Record<string, number> {
  const alreadyReturned = computeAlreadyReturnedByItem(existingReturns);
  const remaining: Record<string, number> = {};
  for (const item of invoice.items) {
    const used = alreadyReturned[item.id] ?? 0;
    remaining[item.id] = Math.max(0, item.quantity - used);
  }
  return remaining;
}

export function buildCreateReturnRequest(input: {
  mode: 'full' | 'partial';
  items: Array<{
    invoiceItemId: string;
    quantity: number;
    maxEligible: number;
  }>;
  restock: boolean;
  notes?: string;
}): { payload: CreateInvoiceReturnRequest } | { error: string } {
  const cleanNotes = (input.notes ?? '').trim();
  if (cleanNotes.length > 255) {
    return { error: 'Return reason / notes must not exceed 255 characters.' };
  }

  if (input.mode === 'full') {
    const hasEligible = input.items.some(item => item.maxEligible > 0);
    if (!hasEligible) {
      return { error: 'No remaining eligible quantities are available to return on this invoice.' };
    }
    return {
      payload: {
        restock: Boolean(input.restock),
        notes: cleanNotes || null,
      },
    };
  }

  if (!input.items.length) {
    return { error: 'Select at least one invoice item with a positive return quantity.' };
  }

  const seen = new Set<number>();
  const items: Array<{ invoice_item_id: number; quantity: number }> = [];
  for (const line of input.items) {
    const itemId = Number(line.invoiceItemId);
    if (!line.invoiceItemId.trim() || !Number.isInteger(itemId) || itemId < 1) {
      return { error: 'Each return line must reference a valid invoice item.' };
    }
    if (seen.has(itemId)) {
      return { error: 'Duplicate invoice items are not allowed in the same return.' };
    }
    if (!Number.isInteger(line.quantity) || line.quantity < 1) {
      return { error: 'Return quantity must be a positive integer.' };
    }
    if (line.quantity > line.maxEligible) {
      return { error: `Return quantity (${line.quantity}) cannot exceed remaining eligible quantity (${line.maxEligible}).` };
    }
    seen.add(itemId);
    items.push({ invoice_item_id: itemId, quantity: line.quantity });
  }

  return {
    payload: {
      items,
      restock: Boolean(input.restock),
      notes: cleanNotes || null,
    },
  };
}

export function resolveDashboardExportType(role: string): ReportExportType {
  // Backend denies active_sales, customer_outstanding, and supplier_outstanding for Viewer.
  return role === 'Viewer' ? 'product_sales' : 'active_sales';
}

export async function fetchAllActiveProductsForExport(
  fetchPage: (params: { page: number; per_page: number; status: 'active' }) => Promise<PaginatedResponse<ProductDto>>,
  maxPages = 25
): Promise<Product[]> {
  const firstPage = await fetchPage({ page: 1, per_page: 100, status: 'active' });
  const results = firstPage.items.map(mapProductDtoToUi);
  const totalPages = Math.min(firstPage.pagination.pages || 1, maxPages);
  for (let p = 2; p <= totalPages; p += 1) {
    const nextPage = await fetchPage({ page: p, per_page: 100, status: 'active' });
    results.push(...nextPage.items.map(mapProductDtoToUi));
  }
  return results;
}

export function formatProductExportRows(
  items: Product[],
  includeCost: boolean
): Array<Record<string, string | number>> {
  return items.map(p => ({
    Product: p.name,
    SKU: p.sku,
    Barcode: p.barcode,
    Category: p.category,
    Stock: p.stock,
    Minimum: p.minimum,
    ...(includeCost ? { Cost: p.cost } : {}),
    Price: p.price,
  }));
}

// Customer Payments
export interface UiCustomerPaymentAllocation {
  id: string;
  invoiceId: string;
  invoiceNumber: string | null;
  allocatedAmount: string;
}

export interface UiCustomerPayment {
  id: string;
  paymentNumber: string;
  customerId: string | null;
  amount: string;
  paymentMethod: PaymentCollectionMethod;
  paidAt: string;
  notes: string | null;
  createdByUserId: string | null;
  createdByName: string | null;
  allocations: UiCustomerPaymentAllocation[];
}

export function mapCustomerPaymentDtoToUi(dto: CustomerPaymentDto): UiCustomerPayment {
  return {
    id: String(dto.id),
    paymentNumber: dto.payment_number,
    customerId: dto.customer_id !== null ? String(dto.customer_id) : null,
    amount: dto.amount,
    paymentMethod: dto.payment_method,
    paidAt: dto.paid_at ?? dto.created_at ?? '',
    notes: dto.notes,
    createdByUserId: dto.created_by_user_id !== null ? String(dto.created_by_user_id) : null,
    createdByName: dto.created_by_name,
    allocations: dto.allocations.map(alloc => ({
      id: String(alloc.id),
      invoiceId: String(alloc.invoice_id),
      invoiceNumber: alloc.invoice_number,
      allocatedAmount: alloc.allocated_amount,
    })),
  };
}

const VALID_PAYMENT_COLLECTION_METHODS: ReadonlySet<string> = new Set(['Cash', 'UPI', 'Card']);

export function parseMoneyToPaise(raw: string | number): number | null {
  const str = typeof raw === 'number' ? (Number.isFinite(raw) ? raw.toString() : '') : raw.trim();
  if (!/^\d+(?:\.\d{1,2})?$/.test(str)) {
    return null;
  }
  const [wholePart, fracPart = ''] = str.split('.');
  const whole = Number(wholePart);
  const paise = Number(fracPart.padEnd(2, '0'));
  const total = whole * 100 + paise;
  return Number.isSafeInteger(total) ? total : null;
}

export function formatPaiseToMoney(paise: number): string {
  const safe = Math.max(0, Math.trunc(paise));
  const whole = Math.floor(safe / 100);
  const frac = safe % 100;
  return `${whole}.${String(frac).padStart(2, '0')}`;
}

export function buildCreateCustomerPaymentRequest(input: {
  amountInput: string | number;
  paymentMethod: string;
  notes?: string | null;
  allocations: Array<{
    invoiceId: string | number;
    invoiceNumber?: string;
    allocatedAmountInput: string | number;
    balanceDue: string | number;
  }>;
}): { payload: CreateCustomerPaymentRequest } | { error: string } {
  const amountPaise = parseMoneyToPaise(input.amountInput);
  if (amountPaise === null || amountPaise <= 0) {
    return { error: 'Payment amount must be a positive amount with at most 2 decimal places.' };
  }

  const cleanMethod = input.paymentMethod.trim();
  if (!VALID_PAYMENT_COLLECTION_METHODS.has(cleanMethod)) {
    return { error: 'Payment method must be Cash, UPI, or Card.' };
  }
  const paymentMethod = cleanMethod as PaymentCollectionMethod;

  const cleanNotes = input.notes?.trim() ?? '';
  if (cleanNotes.length > 255) {
    return { error: 'Notes must not exceed 255 characters.' };
  }

  if (!input.allocations.length) {
    return { error: 'Allocate the payment to at least one open invoice.' };
  }

  const seenInvoiceIds = new Set<number>();
  const allocations: CreateCustomerPaymentAllocationRequest[] = [];
  let allocatedSumPaise = 0;

  for (const line of input.allocations) {
    const invoiceId = typeof line.invoiceId === 'number' ? line.invoiceId : Number(line.invoiceId);
    if (!Number.isInteger(invoiceId) || invoiceId < 1) {
      return { error: 'Invalid invoice selected for payment allocation.' };
    }
    if (seenInvoiceIds.has(invoiceId)) {
      return { error: 'Duplicate invoice allocation is not allowed.' };
    }

    const allocPaise = parseMoneyToPaise(line.allocatedAmountInput);
    if (allocPaise === null || allocPaise <= 0) {
      return { error: 'Every invoice allocation must be greater than zero.' };
    }

    const duePaise = parseMoneyToPaise(line.balanceDue);
    if (duePaise === null || duePaise <= 0) {
      return {
        error: `Invoice ${line.invoiceNumber || `#${invoiceId}`} has no remaining collectible balance.`,
      };
    }

    if (allocPaise > duePaise) {
      return {
        error: `Allocation for ${line.invoiceNumber || `invoice #${invoiceId}`} (${formatPaiseToMoney(allocPaise)}) cannot exceed balance due (${formatPaiseToMoney(duePaise)}).`,
      };
    }

    seenInvoiceIds.add(invoiceId);
    allocatedSumPaise += allocPaise;
    allocations.push({
      invoice_id: invoiceId,
      allocated_amount: formatPaiseToMoney(allocPaise),
    });
  }

  if (allocatedSumPaise !== amountPaise) {
    return {
      error: `Allocated total (${formatPaiseToMoney(allocatedSumPaise)}) must exactly equal payment amount (${formatPaiseToMoney(amountPaise)}).`,
    };
  }

  return {
    payload: {
      amount: formatPaiseToMoney(amountPaise),
      payment_method: paymentMethod,
      notes: cleanNotes || null,
      allocations,
    },
  };
}

export interface FifoAllocationLine {
  invoiceId: string;
  invoiceNumber?: string;
  allocatedAmount: string;
  balanceDue: string;
}

export function allocatePaymentFifo(
  invoices: ReadonlyArray<{
    id: string;
    invoiceNumber?: string;
    issuedAt?: string;
    balanceDue: string;
    returnStatus?: InvoiceReturnStatus;
  }>,
  paymentAmountInput: string | number
):
  | {
      allocations: FifoAllocationLine[];
      allocatedTotal: string;
      remainingUnallocated: string;
    }
  | { error: string } {
  const targetPaise = parseMoneyToPaise(paymentAmountInput);
  if (targetPaise === null || targetPaise <= 0) {
    return { error: 'Payment amount must be a positive amount with at most 2 decimal places.' };
  }

  const eligible = invoices
    .map(inv => ({
      inv,
      duePaise: parseMoneyToPaise(inv.balanceDue) ?? 0,
      issuedMs: inv.issuedAt ? Date.parse(inv.issuedAt) : Number.NaN,
      numericId: Number(inv.id) || 0,
    }))
    .filter(entry => entry.inv.returnStatus !== 'full' && entry.duePaise > 0)
    .sort((a, b) => {
      const aHasTime = Number.isFinite(a.issuedMs);
      const bHasTime = Number.isFinite(b.issuedMs);
      if (aHasTime && bHasTime && a.issuedMs !== b.issuedMs) {
        return a.issuedMs - b.issuedMs;
      }
      if (aHasTime !== bHasTime) {
        return aHasTime ? -1 : 1;
      }
      return a.numericId - b.numericId;
    });

  let remainingPaise = targetPaise;
  let allocatedTotalPaise = 0;
  const allocations: FifoAllocationLine[] = [];

  for (const { inv, duePaise } of eligible) {
    if (remainingPaise <= 0) break;
    const allocPaise = Math.min(remainingPaise, duePaise);
    if (allocPaise > 0) {
      allocations.push({
        invoiceId: inv.id,
        invoiceNumber: inv.invoiceNumber,
        allocatedAmount: formatPaiseToMoney(allocPaise),
        balanceDue: formatPaiseToMoney(duePaise),
      });
      remainingPaise -= allocPaise;
      allocatedTotalPaise += allocPaise;
    }
  }

  return {
    allocations,
    allocatedTotal: formatPaiseToMoney(allocatedTotalPaise),
    remainingUnallocated: formatPaiseToMoney(remainingPaise),
  };
}

export interface AutoCombinedAllocationResult {
  oldAllocationsMap: Record<string, string>;
  oldAllocations: FifoAllocationLine[];
  oldDueTotalPaise: number;
  oldAllocatedTotalPaise: number;
  oldRemainingPaise: number;
  newInvoiceTotalPaise: number;
  newInvoiceAllocatedPaise: number;
  newInvoiceAllocatedAmount: string;
  newInvoiceRemainingPaise: number;
  totalTenderedPaise: number;
  remainingCombinedPaise: number;
  overpaymentPaise: number;
}

/**
 * Automatically allocates received payment in integer paise:
 * 1) Oldest eligible outstanding invoices first (issuedAt asc, id asc),
 * 2) Remainder to the new purchase (up to newInvoiceTotalPaise).
 * Fully returned invoices and zero-balance invoices are excluded.
 */
export function computeAutoCombinedCheckoutAllocation(
  invoices: ReadonlyArray<{
    id: string;
    invoiceNumber?: string;
    issuedAt?: string;
    balanceDue: string;
    returnStatus?: InvoiceReturnStatus;
  }>,
  newInvoiceTotalPaise: number,
  receivedInput: string | number
): AutoCombinedAllocationResult {
  const safeNewTotalPaise = Math.max(0, Math.round(newInvoiceTotalPaise));
  const oldDueTotalPaise = invoices.reduce((sum, inv) => {
    if (inv.returnStatus === 'full') return sum;
    const due = parseMoneyToPaise(inv.balanceDue) ?? 0;
    return sum + (due > 0 ? due : 0);
  }, 0);

  const parsedTendered = parseMoneyToPaise(receivedInput);
  const totalTenderedPaise = parsedTendered !== null && parsedTendered > 0 ? parsedTendered : 0;

  let oldAllocations: FifoAllocationLine[] = [];
  let oldAllocatedTotalPaise = 0;
  const oldAllocationsMap: Record<string, string> = {};

  if (totalTenderedPaise > 0) {
    const fifo = allocatePaymentFifo(invoices, formatPaiseToMoney(totalTenderedPaise));
    if (!('error' in fifo)) {
      oldAllocations = fifo.allocations;
      oldAllocatedTotalPaise = parseMoneyToPaise(fifo.allocatedTotal) ?? 0;
      for (const line of fifo.allocations) {
        oldAllocationsMap[line.invoiceId] = line.allocatedAmount;
      }
    }
  }

  const remainingAfterOldPaise = Math.max(0, totalTenderedPaise - oldAllocatedTotalPaise);
  const newInvoiceAllocatedPaise = Math.min(safeNewTotalPaise, remainingAfterOldPaise);
  const oldRemainingPaise = Math.max(0, oldDueTotalPaise - oldAllocatedTotalPaise);
  const newInvoiceRemainingPaise = Math.max(0, safeNewTotalPaise - newInvoiceAllocatedPaise);
  const remainingCombinedPaise = oldRemainingPaise + newInvoiceRemainingPaise;
  const overpaymentPaise = Math.max(
    0,
    totalTenderedPaise - (oldAllocatedTotalPaise + newInvoiceAllocatedPaise)
  );

  return {
    oldAllocationsMap,
    oldAllocations,
    oldDueTotalPaise,
    oldAllocatedTotalPaise,
    oldRemainingPaise,
    newInvoiceTotalPaise: safeNewTotalPaise,
    newInvoiceAllocatedPaise,
    newInvoiceAllocatedAmount: formatPaiseToMoney(newInvoiceAllocatedPaise),
    newInvoiceRemainingPaise,
    totalTenderedPaise,
    remainingCombinedPaise,
    overpaymentPaise,
  };
}

export interface PaymentAllocationSummary {
  paymentAmountPaise: number;
  allocatedTotalPaise: number;
  remainingUnallocatedPaise: number;
  paymentAmount: string;
  allocatedTotal: string;
  remainingUnallocated: string;
  isExactMatch: boolean;
}

export function computePaymentAllocationSummary(
  paymentAmountInput: string | number,
  allocationInputs: ReadonlyArray<string | number>
): PaymentAllocationSummary {
  const paymentAmountPaise = parseMoneyToPaise(paymentAmountInput) ?? 0;
  let allocatedTotalPaise = 0;
  for (const raw of allocationInputs) {
    const p = parseMoneyToPaise(raw);
    if (p !== null && p > 0) {
      allocatedTotalPaise += p;
    }
  }
  const remainingUnallocatedPaise = paymentAmountPaise - allocatedTotalPaise;
  const remainingSign = remainingUnallocatedPaise < 0 ? '-' : '';
  return {
    paymentAmountPaise,
    allocatedTotalPaise,
    remainingUnallocatedPaise,
    paymentAmount: formatPaiseToMoney(paymentAmountPaise),
    allocatedTotal: formatPaiseToMoney(allocatedTotalPaise),
    remainingUnallocated: `${remainingSign}${formatPaiseToMoney(Math.abs(remainingUnallocatedPaise))}`,
    isExactMatch: paymentAmountPaise > 0 && allocatedTotalPaise > 0 && remainingUnallocatedPaise === 0,
  };
}

export function generateIdempotencyKey(): string {
  if (typeof globalThis.crypto?.randomUUID === 'function') {
    return globalThis.crypto.randomUUID();
  }
  return `pay-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

// Combined POS Checkout (Invoice + Old Dues Settlement)
export interface UiCombinedCheckoutResult {
  invoice: UiInvoice;
  payment: UiCustomerPayment;
  customerBalance: string;
  updatedInvoices: UpdatedPaymentInvoiceDto[];
}

export function mapCombinedCheckoutResponseToUi(
  dto: CombinedCheckoutResponse
): UiCombinedCheckoutResult {
  return {
    invoice: mapInvoiceDtoToUi(dto.invoice),
    payment: mapCustomerPaymentDtoToUi(dto.payment),
    customerBalance: dto.customer_balance,
    updatedInvoices: dto.updated_invoices,
  };
}

export interface CombinedInvoiceTotalsPaise {
  subtotalPaise: number;
  discountPaise: number;
  taxPaise: number;
  totalPaise: number;
  subtotal: string;
  discount: string;
  tax: string;
  total: string;
}

export function computeCombinedInvoiceTotalsPaise(
  items: ReadonlyArray<{ unitPrice: string | number; quantity: number }>,
  discountPercentInput: string | number = 0
): CombinedInvoiceTotalsPaise | { error: string } {
  let subtotalPaise = 0;
  for (const item of items) {
    if (!Number.isInteger(item.quantity) || item.quantity < 1) {
      return { error: 'Each item quantity must be a positive integer.' };
    }
    const unitPaise = parseMoneyToPaise(item.unitPrice);
    if (unitPaise === null || unitPaise < 0) {
      return { error: 'Invalid item unit price.' };
    }
    subtotalPaise += unitPaise * item.quantity;
  }

  const discountBps = parseMoneyToPaise(discountPercentInput);
  if (discountBps === null || discountBps < 0 || discountBps > 10000) {
    return { error: 'Discount percentage must be between 0 and 100 with at most 2 decimal places.' };
  }

  // ROUND_HALF_UP matching Decimal(subtotal * discount_percent / 100).quantize("0.01")
  const discountPaise = Math.floor((subtotalPaise * discountBps + 5000) / 10000);
  const netAfterDiscountPaise = subtotalPaise - discountPaise;
  // Backend rounds 18% GST to nearest integer rupee (ROUND_HALF_UP)
  const taxRupees = Math.floor((netAfterDiscountPaise * 18 + 5000) / 10000);
  const taxPaise = taxRupees * 100;
  const totalPaise = netAfterDiscountPaise + taxPaise;

  return {
    subtotalPaise,
    discountPaise,
    taxPaise,
    totalPaise,
    subtotal: formatPaiseToMoney(subtotalPaise),
    discount: formatPaiseToMoney(discountPaise),
    tax: formatPaiseToMoney(taxPaise),
    total: formatPaiseToMoney(totalPaise),
  };
}

export function buildCombinedCheckoutRequest(input: {
  customerId: string | number;
  discountPercent?: string | number;
  maxDiscountPercent?: number;
  paymentMethod: string;
  totalTenderedInput: string | number;
  notes?: string | null;
  items: ReadonlyArray<{ productId: string | number; quantity: number }>;
  oldInvoiceAllocations: ReadonlyArray<{
    invoiceId: string | number;
    invoiceNumber?: string;
    allocatedAmountInput: string | number;
    balanceDue: string | number;
    returnStatus?: InvoiceReturnStatus;
  }>;
  newInvoiceAllocatedAmountInput: string | number;
  newInvoiceTotalPaise?: number;
}): { payload: CombinedCheckoutRequest } | { error: string } {
  const customerIdNum =
    typeof input.customerId === 'number' ? input.customerId : Number(input.customerId);
  if (!Number.isInteger(customerIdNum) || customerIdNum < 1) {
    return { error: 'A valid registered customer is required for combined checkout.' };
  }

  const cleanMethod = input.paymentMethod.trim();
  if (!VALID_PAYMENT_COLLECTION_METHODS.has(cleanMethod)) {
    return { error: 'Combined checkout payment method must be Cash, UPI, or Card.' };
  }
  const paymentMethod = cleanMethod as PaymentCollectionMethod;

  const rawDiscount = input.discountPercent ?? 0;
  const discountBps = parseMoneyToPaise(rawDiscount);
  const maxDiscount = input.maxDiscountPercent ?? 100;
  const maxDiscountBps = parseMoneyToPaise(maxDiscount) ?? 10000;
  if (discountBps === null || discountBps < 0 || discountBps > maxDiscountBps) {
    return { error: `Discount must be between 0% and ${maxDiscount}% with at most 2 decimal places.` };
  }
  const discountPercent = discountBps / 100;

  const totalTenderedPaise = parseMoneyToPaise(input.totalTenderedInput);
  if (totalTenderedPaise === null || totalTenderedPaise <= 0) {
    return { error: 'Total tendered amount must be greater than zero.' };
  }

  const cleanNotes = input.notes?.trim() ?? '';
  if (cleanNotes.length > 255) {
    return { error: 'Notes must not exceed 255 characters.' };
  }

  if (!input.items.length) {
    return { error: 'Add at least one product to the cart.' };
  }
  const seenProducts = new Set<number>();
  const items: Array<{ product_id: number; quantity: number }> = [];
  for (const line of input.items) {
    const pid = typeof line.productId === 'number' ? line.productId : Number(line.productId);
    if (!Number.isInteger(pid) || pid < 1) {
      return { error: 'Invalid product selected in cart.' };
    }
    if (seenProducts.has(pid)) {
      return { error: 'Duplicate products in cart are not permitted.' };
    }
    if (!Number.isInteger(line.quantity) || line.quantity < 1) {
      return { error: 'Item quantity must be a positive integer.' };
    }
    seenProducts.add(pid);
    items.push({ product_id: pid, quantity: line.quantity });
  }

  const seenInvoices = new Set<number>();
  const oldAllocations: CombinedCheckoutOldAllocationRequest[] = [];
  let oldAllocSumPaise = 0;

  for (const alloc of input.oldInvoiceAllocations) {
    const invId = typeof alloc.invoiceId === 'number' ? alloc.invoiceId : Number(alloc.invoiceId);
    if (!Number.isInteger(invId) || invId < 1) {
      return { error: 'Invalid old invoice selected for allocation.' };
    }
    if (seenInvoices.has(invId)) {
      return { error: 'Duplicate old invoice allocation is not allowed.' };
    }
    if (alloc.returnStatus === 'full') {
      return {
        error: `Invoice ${alloc.invoiceNumber || `#${invId}`} is fully returned and cannot accept payment.`,
      };
    }
    const allocPaise = parseMoneyToPaise(alloc.allocatedAmountInput);
    if (allocPaise === null || allocPaise <= 0) {
      return { error: 'Each old invoice allocation must be greater than zero.' };
    }
    const duePaise = parseMoneyToPaise(alloc.balanceDue);
    if (duePaise === null || duePaise <= 0) {
      return {
        error: `Invoice ${alloc.invoiceNumber || `#${invId}`} has no remaining collectible balance.`,
      };
    }
    if (allocPaise > duePaise) {
      return {
        error: `Allocation for ${alloc.invoiceNumber || `invoice #${invId}`} (${formatPaiseToMoney(allocPaise)}) cannot exceed collectible balance (${formatPaiseToMoney(duePaise)}).`,
      };
    }
    seenInvoices.add(invId);
    oldAllocSumPaise += allocPaise;
    oldAllocations.push({
      invoice_id: invId,
      allocated_amount: formatPaiseToMoney(allocPaise),
    });
  }

  const newInvAllocPaise = parseMoneyToPaise(input.newInvoiceAllocatedAmountInput);
  if (newInvAllocPaise === null || newInvAllocPaise < 0) {
    return { error: 'New invoice allocated amount must be zero or greater.' };
  }
  if (
    input.newInvoiceTotalPaise !== undefined &&
    newInvAllocPaise > input.newInvoiceTotalPaise
  ) {
    return {
      error: `New invoice allocation (${formatPaiseToMoney(newInvAllocPaise)}) cannot exceed new invoice total (${formatPaiseToMoney(input.newInvoiceTotalPaise)}).`,
    };
  }

  if (oldAllocSumPaise + newInvAllocPaise !== totalTenderedPaise) {
    return {
      error: `Allocated total (${formatPaiseToMoney(oldAllocSumPaise + newInvAllocPaise)}) must exactly equal total tendered (${formatPaiseToMoney(totalTenderedPaise)}).`,
    };
  }

  return {
    payload: {
      customer_id: customerIdNum,
      discount_percent: discountPercent,
      payment_method: paymentMethod,
      total_tendered: formatPaiseToMoney(totalTenderedPaise),
      notes: cleanNotes || null,
      items,
      old_invoice_allocations: oldAllocations,
      new_invoice_allocated_amount: formatPaiseToMoney(newInvAllocPaise),
    },
  };
}

export interface CombinedCheckoutAttempt {
  userId: string;
  shopId: string;
  customerId: string;
  idempotencyKey: string;
  payload: CombinedCheckoutRequest;
  startedAtMs: number;
}

export function isSameCombinedCheckoutPayload(
  a: CombinedCheckoutRequest,
  b: CombinedCheckoutRequest
): boolean {
  if (a.customer_id !== b.customer_id) return false;
  if ((a.discount_percent ?? 0) !== (b.discount_percent ?? 0)) return false;
  if (a.payment_method !== b.payment_method) return false;
  if (String(a.total_tendered) !== String(b.total_tendered)) return false;
  if ((a.notes ?? null) !== (b.notes ?? null)) return false;
  if (String(a.new_invoice_allocated_amount) !== String(b.new_invoice_allocated_amount)) return false;

  const itemsA = [...a.items].sort((x, y) => x.product_id - y.product_id);
  const itemsB = [...b.items].sort((x, y) => x.product_id - y.product_id);
  if (itemsA.length !== itemsB.length) return false;
  if (!itemsA.every((it, idx) => it.product_id === itemsB[idx].product_id && it.quantity === itemsB[idx].quantity)) {
    return false;
  }

  const oldA = [...a.old_invoice_allocations].sort((x, y) => x.invoice_id - y.invoice_id);
  const oldB = [...b.old_invoice_allocations].sort((x, y) => x.invoice_id - y.invoice_id);
  if (oldA.length !== oldB.length) return false;
  return oldA.every(
    (al, idx) =>
      al.invoice_id === oldB[idx].invoice_id &&
      String(al.allocated_amount) === String(oldB[idx].allocated_amount)
  );
}

export function canRetryCombinedCheckoutAttempt(
  attempt: CombinedCheckoutAttempt | null,
  currentPayload: CombinedCheckoutRequest | null,
  context?: { userId: string | number; shopId: string | number; customerId: string | number }
): { allowed: boolean; reason: string | null } {
  if (!attempt) return { allowed: true, reason: null };
  if (
    context &&
    (attempt.userId !== String(context.userId) ||
      attempt.shopId !== String(context.shopId) ||
      attempt.customerId !== String(context.customerId))
  ) {
    return { allowed: false, reason: 'Pending combined checkout belongs to a different user, shop, or customer.' };
  }
  if (!currentPayload || !isSameCombinedCheckoutPayload(attempt.payload, currentPayload)) {
    return {
      allowed: false,
      reason: 'Modified combined checkout payload cannot reuse an existing idempotency key.',
    };
  }
  return { allowed: true, reason: null };
}
