import assert from 'node:assert/strict';
import test from 'node:test';

import type {
  CombinedCheckoutResponse,
  ContactDto,
  CustomerPaymentDto,
  InventoryItemDto,
  InvoiceDto,
  InvoiceReturnDto,
  PaginatedResponse,
  ProductDto,
  PurchaseDto,
  StockMovementDto,
} from '../../types/api';
import {
  allocatePaymentFifo,
  buildAdjustPartPool,
  buildCombinedCheckoutRequest,
  buildCreateCustomerPaymentRequest,
  buildCreateInvoiceRequest,
  buildCreatePurchaseRequest,
  buildCreateReturnRequest,
  canRetryCombinedCheckoutAttempt,
  computeAutoCombinedCheckoutAllocation,
  computeCombinedInvoiceTotalsPaise,
  computePaymentAllocationSummary,
  computeRemainingReturnQuantities,
  extractCatalogueFilterOptions,
  fetchAllActiveProductsForExport,
  fetchBoundedCatalogueOptions,
  formatMovementKindMeta,
  formatPaiseToMoney,
  formatProductExportRows,
  generateIdempotencyKey,
  isSameCombinedCheckoutPayload,
  mapCombinedCheckoutResponseToUi,
  mapContactDtoToUi,
  mapCustomerPaymentDtoToUi,
  mapInventoryItemDtoToUi,
  mapInvoiceDtoToUi,
  mapInvoiceReturnDtoToUi,
  mapProductDtoToUi,
  mapPurchaseDtoToUi,
  mapStockFilterToApi,
  mergeSelectedOption,
  mergeUniqueById,
  mapStockMovementDtoToUi,
  mapUiContactToCreateRequest,
  mapUiContactToUpdateRequest,
  mapUiDraftToCreateProduct,
  mapUiDraftToUpdateProduct,
  parseMoneyToPaise,
  resolveDashboardExportType,
  validateContactForm,
  validateShopProfileForm,
  validateStockAdjustmentInput,
} from '../businessAdapters';

test('mapProductDtoToUi preserves numeric id as string and handles omitted Billing Staff cost_price', () => {
  const dtoWithCost: ProductDto = {
    id: 42,
    shop_id: 7,
    name: 'Brake Pad',
    sku: 'BP-42',
    barcode: '890123456',
    brand: 'Bosch',
    category: 'Brakes',
    vehicle_make: 'Maruti',
    vehicle_model: 'Swift',
    vehicle_year: '2022',
    vehicle_variant: 'VXI',
    part_number: 'OEM-42',
    cost_price: '250.50',
    selling_price: '450.00',
    stock: 12,
    min_stock: 3,
    rack_location: 'A-12',
    description: null,
    image_url: null,
    is_active: true,
    created_at: null,
    updated_at: null,
  };

  const ui = mapProductDtoToUi(dtoWithCost);
  assert.equal(ui.id, '42');
  assert.equal(ui.cost, 250.5);
  assert.equal(ui.price, 450);
  assert.equal(ui.minimum, 3);
  assert.equal(ui.rack, 'A-12');
  assert.equal(ui.manufacturer, 'Maruti');
  assert.equal(ui.model, 'Swift');

  const dtoNoCost: ProductDto = { ...dtoWithCost };
  delete dtoNoCost.cost_price;
  const uiBilling = mapProductDtoToUi(dtoNoCost);
  assert.equal(uiBilling.cost, 0);
});

test('mapUiDraftToUpdateProduct omits stock so PATCH never mutates stock', () => {
  const draft = {
    id: '42',
    name: ' Brake Pad ',
    sku: 'BP-42',
    barcode: '890123456',
    brand: 'Bosch',
    category: 'Brakes',
    manufacturer: 'Maruti',
    model: 'Swift',
    year: '2022',
    variant: 'VXI',
    part: 'OEM-42',
    cost: 250,
    price: 450,
    stock: 999,
    minimum: 4,
    rack: 'A-12',
    description: '',
    image: '',
    active: true,
  };

  const createPayload = mapUiDraftToCreateProduct(draft);
  assert.equal(createPayload.stock, 999);
  assert.equal(createPayload.cost_price, '250.00');

  const updatePayload = mapUiDraftToUpdateProduct(draft);
  assert.equal('stock' in updatePayload, false);
  assert.equal(updatePayload.name, 'Brake Pad');
  assert.equal(updatePayload.min_stock, 4);
});

test('mapStockFilterToApi and validateShopProfileForm', () => {
  assert.equal(mapStockFilterToApi('Low stock'), 'low');
  assert.equal(mapStockFilterToApi('Out of stock'), 'out');
  assert.equal(mapStockFilterToApi('All stock'), '');

  assert.equal(
    validateShopProfileForm({ name: 'A', gstin: '', phone: '', address: '' }),
    'Shop name must be between 2 and 150 characters.'
  );
  assert.equal(
    validateShopProfileForm({ name: 'Apex Spares', gstin: '29ABCDE1234F1Z5', phone: '9876543210', address: 'MG Road' }),
    null
  );
});

test('fetchBoundedCatalogueOptions collects options across pages and respects maxPages bound', async () => {
  const mkItem = (id: number, category: string, vehicle_make: string, vehicle_model: string): ProductDto => ({
    id,
    shop_id: 1,
    name: `Part ${id}`,
    sku: `SKU-${id}`,
    barcode: `89000${id}`,
    brand: 'Bosch',
    category,
    vehicle_make,
    vehicle_model,
    vehicle_year: '2023',
    vehicle_variant: 'Petrol',
    part_number: `PN-${id}`,
    selling_price: '100.00',
    stock: 5,
    min_stock: 2,
    rack_location: 'A1',
    description: null,
    image_url: null,
    is_active: true,
    created_at: null,
    updated_at: null,
  });

  const pagesVisited: number[] = [];
  const options = await fetchBoundedCatalogueOptions(async (page, perPage): Promise<PaginatedResponse<ProductDto>> => {
    pagesVisited.push(page);
    assert.equal(perPage, 100);
    if (page === 1) {
      return {
        items: [mkItem(1, 'Brakes', 'Hyundai', 'i20')],
        pagination: { page: 1, per_page: 100, total: 2, pages: 2 },
      };
    }
    return {
      items: [mkItem(2, 'Filters', 'Tata', 'Nexon')],
      pagination: { page: 2, per_page: 100, total: 2, pages: 2 },
    };
  });

  assert.deepEqual(pagesVisited, [1, 2]);
  assert.deepEqual(options.categories, ['Brakes', 'Filters']);
  assert.deepEqual(options.manufacturers, ['Hyundai', 'Tata']);
  assert.ok(options.fitmentSuggestions.includes('Nexon'));

  // Bounded stop at maxPages=2 even if backend reports 10 pages
  const boundedPages: number[] = [];
  await fetchBoundedCatalogueOptions(async (page): Promise<PaginatedResponse<ProductDto>> => {
    boundedPages.push(page);
    return {
      items: [mkItem(page, `Cat${page}`, `Make${page}`, `Model${page}`)],
      pagination: { page, per_page: 100, total: 1000, pages: 10 },
    };
  }, 2);
  assert.deepEqual(boundedPages, [1, 2]);

  // extractCatalogueFilterOptions deduplicates & trims
  const deduped = extractCatalogueFilterOptions([
    mkItem(1, ' Brakes ', ' Tata ', ' Nexon '),
    mkItem(2, 'Brakes', 'Tata', 'Nexon'),
  ]);
  assert.deepEqual(deduped.categories, ['Brakes']);
  assert.deepEqual(deduped.manufacturers, ['Tata']);
});

test('mapContactDtoToUi and contact request mappers preserve numeric IDs and omit balance', () => {
  const dto: ContactDto = {
    id: 19,
    shop_id: 3,
    name: 'Southern Auto Distributors',
    phone: '9876543210',
    email: 'sales@southern.example',
    address: '12 Anna Salai, Chennai',
    gstin: '33AAACS1234F1Z5',
    balance: '1450.75',
    is_active: true,
    created_at: null,
    updated_at: null,
  };

  const ui = mapContactDtoToUi(dto);
  assert.equal(ui.id, '19');
  assert.equal(ui.gst, '33AAACS1234F1Z5');
  assert.equal(ui.balance, 1450.75);
  assert.equal(ui.isActive, true);

  const createPayload = mapUiContactToCreateRequest({ ...ui, name: '  Southern Auto  ', balance: 99999 });
  assert.equal(createPayload.name, 'Southern Auto');
  assert.equal('balance' in createPayload, false);
  assert.equal('is_active' in createPayload, false);

  const updatePayload = mapUiContactToUpdateRequest({ ...ui, email: '', gst: '', balance: 99999 });
  assert.equal(updatePayload.email, '');
  assert.equal(updatePayload.gstin, '');
  assert.equal('balance' in updatePayload, false);

  assert.equal(
    validateContactForm({ name: '', phone: '9876543210', email: '', gst: '' }),
    'Name is required and must not exceed 150 characters.'
  );
  assert.equal(
    validateContactForm({ name: 'Rahul', phone: '9876543210', email: 'bad-email', gst: '' }),
    'Please enter a valid email address (max 150 characters).'
  );
  assert.equal(
    validateContactForm({ name: 'Rahul', phone: '9876543210', email: 'rahul@example.com', gst: '29ABCDE1234F1Z5' }),
    null
  );
});

test('inventory, stock movement, and stock adjustment adapters preserve numeric IDs and validate input', () => {
  const invDto: InventoryItemDto = {
    id: 105,
    shop_id: 2,
    name: 'Oil Filter',
    sku: 'OF-105',
    barcode: '890105',
    brand: 'Bosch',
    category: 'Filters',
    vehicle_make: 'Tata',
    vehicle_model: 'Nexon',
    vehicle_year: '2023',
    vehicle_variant: 'Diesel',
    part_number: 'PN-105',
    selling_price: '320.00',
    stock: 3,
    min_stock: 5,
    rack_location: 'B-02',
    description: null,
    image_url: null,
    is_active: true,
    created_at: null,
    updated_at: null,
    stock_status: 'low_stock',
  };

  const uiInv = mapInventoryItemDtoToUi(invDto);
  assert.equal(uiInv.id, '105');
  assert.equal(uiInv.stockStatus, 'low_stock');
  assert.equal(uiInv.stockValue, undefined);

  const movDto: StockMovementDto = {
    id: 88,
    shop_id: 2,
    movement_code: 'MOV-ABC123',
    product_id: 105,
    product_name: 'Oil Filter',
    quantity: -2,
    movement_kind: 'adjustment_out',
    reason: 'Damaged unit',
    reference_type: 'inventory_adjustment',
    reference_id: 105,
    user_id: 1,
    actor_role: 'Admin',
    occurred_at: '2026-12-11T12:00:00Z',
  };

  const uiMov = mapStockMovementDtoToUi(movDto);
  assert.equal(uiMov.id, '88');
  assert.equal(uiMov.productId, '105');
  assert.equal(uiMov.quantity, -2);
  assert.equal(uiMov.movementCode, 'MOV-ABC123');
  assert.equal(formatMovementKindMeta(uiMov.movementKind).label, 'Adjustment Out');

  assert.deepEqual(validateStockAdjustmentInput({ productId: 0, quantity: 5, reason: 'Restock' }), {
    error: 'Please select a valid spare part.',
  });
  assert.deepEqual(validateStockAdjustmentInput({ productId: 105, quantity: 0, reason: 'Restock' }), {
    error: 'Quantity must be a non-zero integer.',
  });
  assert.deepEqual(validateStockAdjustmentInput({ productId: 105, quantity: 5, reason: '   ' }), {
    error: 'Adjustment reason is required.',
  });
  assert.deepEqual(validateStockAdjustmentInput({ productId: 105, quantity: -2, reason: ' Damaged ' }), {
    payload: { product_id: 105, quantity: -2, reason: 'Damaged' },
  });

  // buildAdjustPartPool preserves scanned product when query is empty, and uses search results when searching
  const poolEmptyQuery = buildAdjustPartPool([uiInv], { ...uiInv, id: '999', name: 'Scanned Part' }, '');
  assert.equal(poolEmptyQuery.length, 2);
  assert.equal(poolEmptyQuery[0].id, '999');

  const poolWithQuery = buildAdjustPartPool([uiInv], { ...uiInv, id: '999', name: 'Scanned Part' }, 'Oil');
  assert.equal(poolWithQuery.length, 1);
  assert.equal(poolWithQuery[0].id, '105');

  const poolNoMatch = buildAdjustPartPool([], { ...uiInv, id: '999', name: 'Scanned Part' }, 'Missing');
  assert.equal(poolNoMatch.length, 0);
});

test('purchase adapters map list/detail DTOs and validate multi-item create payloads', () => {
  const dto: PurchaseDto = {
    id: 77,
    shop_id: 2,
    purchase_number: 'PUR-20261212-ABCD12',
    supplier_id: 14,
    supplier_name: 'Southern Auto Distributors',
    purchased_at: '2026-12-12T04:00:00Z',
    total_amount: '1450.50',
    created_by_user_id: 1,
    created_at: '2026-12-12T04:00:00Z',
    items: [
      {
        id: 101,
        shop_id: 2,
        purchase_id: 77,
        product_id: 5,
        product_name: 'Brake Pad',
        unit_cost: '250.25',
        quantity: 2,
        line_total: '500.50',
      },
      {
        id: 102,
        shop_id: 2,
        purchase_id: 77,
        product_id: 8,
        product_name: 'Oil Filter',
        unit_cost: '190.00',
        quantity: 5,
        line_total: '950.00',
      },
    ],
  };

  const ui = mapPurchaseDtoToUi(dto);
  assert.equal(ui.id, '77');
  assert.equal(ui.purchaseNumber, 'PUR-20261212-ABCD12');
  assert.equal(ui.supplierId, '14');
  assert.equal(ui.totalAmount, 1450.5);
  assert.equal(ui.itemCount, 2);
  assert.equal(ui.totalUnits, 7);
  assert.equal(ui.items[0].productId, '5');
  assert.equal(ui.items[0].unitCost, 250.25);

  assert.deepEqual(buildCreatePurchaseRequest({ supplierId: '', lines: [{ productId: '5', quantity: 1 }] }), {
    error: 'Please select an active supplier.',
  });
  assert.deepEqual(buildCreatePurchaseRequest({ supplierId: '14', lines: [] }), {
    error: 'Add at least one spare part to record a purchase.',
  });
  assert.deepEqual(
    buildCreatePurchaseRequest({
      supplierId: '14',
      lines: [
        { productId: '5', quantity: 2 },
        { productId: '5', quantity: 3 },
      ],
    }),
    { error: 'Duplicate product lines are not allowed. Combine quantities on one line.' }
  );
  assert.deepEqual(buildCreatePurchaseRequest({ supplierId: '14', lines: [{ productId: '5', quantity: 0 }] }), {
    error: 'Each purchase line quantity must be a positive integer.',
  });
  assert.deepEqual(
    buildCreatePurchaseRequest({
      supplierId: '14',
      lines: [
        { productId: '5', quantity: 2 },
        { productId: '8', quantity: 5 },
      ],
    }),
    {
      payload: {
        supplier_id: 14,
        items: [
          { product_id: 5, quantity: 2 },
          { product_id: 8, quantity: 5 },
        ],
      },
    }
  );

  // mergeSelectedOption preserves selected items during search & deduplicates
  const p1 = { id: '1', name: 'Part 1' };
  const p2 = { id: '2', name: 'Part 2' };
  const p105 = { id: '105', name: 'Part 105' };
  assert.deepEqual(mergeSelectedOption([p105], [p1, null, p105]), [p1, p105]);
  assert.deepEqual(mergeUniqueById([p1, p2], [p2, p105]), [p1, p2, p105]);
});

test('mapInvoiceDtoToUi preserves historical snapshots, return/payment statuses, and Billing Staff cost omission', () => {
  const ownerDto: InvoiceDto = {
    id: 301,
    shop_id: 4,
    invoice_number: 'INV-20261212-AB12',
    customer_id: 22,
    customer_name: 'Sharma Motors',
    customer_phone: '9876543210',
    issued_at: '2026-12-12T05:30:00Z',
    subtotal: '1000.00',
    discount_amount: '100.00',
    tax_amount: '162.00',
    total_amount: '1062.00',
    paid_amount: '500.00',
    balance_due: '562.00',
    payment_method: 'UPI',
    payment_status: 'partial',
    return_status: 'partial',
    created_by_user_id: 1,
    created_at: '2026-12-12T05:30:00Z',
    items: [
      {
        id: 901,
        shop_id: 4,
        invoice_id: 301,
        product_id: 11,
        product_name: 'Historical Brake Pad',
        sku: 'BP-OLD-11',
        unit_price: '250.00',
        cost_price_snapshot: '150.00',
        quantity: 2,
        line_total: '500.00',
      },
      {
        id: 902,
        shop_id: 4,
        invoice_id: 301,
        product_id: 12,
        product_name: 'Legacy Spark Plug',
        sku: 'SP-OLD-12',
        unit_price: '125.00',
        cost_price_snapshot: null,
        quantity: 4,
        line_total: '500.00',
      },
    ],
  };

  const uiOwner = mapInvoiceDtoToUi(ownerDto);
  assert.equal(uiOwner.id, '301');
  assert.equal(uiOwner.invoiceNumber, 'INV-20261212-AB12');
  assert.equal(uiOwner.customerId, '22');
  assert.equal(uiOwner.subtotal, '1000.00');
  assert.equal(uiOwner.discountAmount, '100.00');
  assert.equal(uiOwner.taxAmount, '162.00');
  assert.equal(uiOwner.totalAmount, '1062.00');
  assert.equal(uiOwner.paidAmount, '500.00');
  assert.equal(uiOwner.balanceDue, '562.00');
  assert.equal(uiOwner.paymentStatus, 'partial');
  assert.equal(uiOwner.returnStatus, 'partial');
  assert.equal(uiOwner.totalUnits, 6);
  assert.equal(uiOwner.items[0].costPriceSnapshot, '150.00');
  assert.equal(uiOwner.items[1].costPriceSnapshot, null);

  // Billing Staff DTO omits cost_price_snapshot completely
  const billingDto: InvoiceDto = {
    ...ownerDto,
    customer_id: null,
    payment_method: 'Credit',
    payment_status: 'unpaid',
    return_status: 'full',
    paid_amount: '0.00',
    balance_due: '1062.00',
    items: ownerDto.items.map(it => {
      const copy = { ...it };
      delete copy.cost_price_snapshot;
      return copy;
    }),
  };
  const uiBilling = mapInvoiceDtoToUi(billingDto);
  assert.equal(uiBilling.customerId, null);
  assert.equal(uiBilling.paymentStatus, 'unpaid');
  assert.equal(uiBilling.returnStatus, 'full');
  assert.equal('costPriceSnapshot' in uiBilling.items[0], false);

  // Paid status check
  const paidUi = mapInvoiceDtoToUi({ ...ownerDto, payment_status: 'paid', return_status: 'none', paid_amount: '1062.00', balance_due: '0.00' });
  assert.equal(paidUi.paymentStatus, 'paid');
  assert.equal(paidUi.returnStatus, 'none');
});

test('buildCreateInvoiceRequest supports walk-in, registered, payment methods, and rejects invalid/extra fields', () => {
  // 1. Walk-in Cash (omitted paid_amount -> full settlement)
  const walkin = buildCreateInvoiceRequest({
    customerId: null,
    customerName: '  ',
    customerPhone: ' 9800112233 ',
    discountPercent: 10,
    paymentMethod: 'Cash',
    paidAmountInput: '',
    items: [{ productId: '5', quantity: 2 }],
  });
  assert.ok('payload' in walkin);
  assert.deepEqual(walkin.payload, {
    customer_id: null,
    customer_name: 'Walk-in Customer',
    customer_phone: '9800112233',
    discount_percent: 10,
    payment_method: 'Cash',
    items: [{ product_id: 5, quantity: 2 }],
  });
  assert.deepEqual(Object.keys(walkin.payload).sort(), [
    'customer_id',
    'customer_name',
    'customer_phone',
    'discount_percent',
    'items',
    'payment_method',
  ]);

  // 2. Registered customer UPI partial payment
  const regUpi = buildCreateInvoiceRequest({
    customerId: '18',
    customerName: 'Client Override Should Be Ignored',
    customerPhone: '0000',
    discountPercent: 5,
    paymentMethod: 'UPI',
    paidAmountInput: '250.5',
    items: [
      { productId: '5', quantity: 1 },
      { productId: '9', quantity: 3 },
    ],
  });
  assert.ok('payload' in regUpi);
  assert.deepEqual(regUpi.payload, {
    customer_id: 18,
    discount_percent: 5,
    payment_method: 'UPI',
    paid_amount: '250.50',
    items: [
      { product_id: 5, quantity: 1 },
      { product_id: 9, quantity: 3 },
    ],
  });
  assert.equal('customer_name' in regUpi.payload, false);
  assert.equal('tax_amount' in regUpi.payload, false);
  assert.equal('total_amount' in regUpi.payload, false);

  // 3. Card & Credit methods
  const cardRes = buildCreateInvoiceRequest({
    customerId: '18',
    paymentMethod: 'Card',
    items: [{ productId: '5', quantity: 1 }],
  });
  assert.ok('payload' in cardRes);
  assert.equal(cardRes.payload.payment_method, 'Card');

  const creditRes = buildCreateInvoiceRequest({
    customerId: '18',
    paymentMethod: 'Credit',
    items: [{ productId: '5', quantity: 1 }],
  });
  assert.ok('payload' in creditRes);
  assert.equal(creditRes.payload.paid_amount, '0.00');

  // 4. Reject invalid values
  assert.ok('error' in buildCreateInvoiceRequest({ paymentMethod: 'Cash', items: [] }));
  assert.ok('error' in buildCreateInvoiceRequest({ paymentMethod: 'Crypto', items: [{ productId: '5', quantity: 1 }] }));
  assert.ok('error' in buildCreateInvoiceRequest({ paymentMethod: 'Credit', paidAmountInput: '10', items: [{ productId: '5', quantity: 1 }] }));
  assert.ok('error' in buildCreateInvoiceRequest({ paymentMethod: 'Cash', discountPercent: 20, maxDiscountPercent: 15, items: [{ productId: '5', quantity: 1 }] }));
  assert.ok('error' in buildCreateInvoiceRequest({ paymentMethod: 'Cash', items: [{ productId: '5', quantity: 1 }, { productId: '5', quantity: 2 }] }));
  assert.ok('error' in buildCreateInvoiceRequest({ paymentMethod: 'Cash', items: [{ productId: '5', quantity: 0 }] }));
  assert.ok('error' in buildCreateInvoiceRequest({ paymentMethod: 'Cash', paidAmountInput: '12.345', items: [{ productId: '5', quantity: 1 }] }));
});

test('return adapters map DTOs, compute remaining eligible quantities, and validate return payloads', () => {
  const invoiceDto: InvoiceDto = {
    id: 50,
    shop_id: 2,
    invoice_number: 'INV-20261212-0050',
    customer_id: 18,
    customer_name: 'Ramesh Motors',
    customer_phone: '9800000018',
    issued_at: '2026-12-12T06:00:00Z',
    subtotal: '500.00',
    discount_amount: '0.00',
    tax_amount: '90.00',
    total_amount: '590.00',
    paid_amount: '200.00',
    balance_due: '390.00',
    payment_method: 'UPI',
    payment_status: 'partial',
    return_status: 'partial',
    created_by_user_id: 1,
    created_at: '2026-12-12T06:00:00Z',
    items: [
      {
        id: 101,
        shop_id: 2,
        invoice_id: 50,
        product_id: 5,
        product_name: 'Brake Pad',
        sku: 'SKU-BP-1',
        unit_price: '100.00',
        quantity: 3,
        line_total: '300.00',
      },
      {
        id: 102,
        shop_id: 2,
        invoice_id: 50,
        product_id: 6,
        product_name: 'Oil Filter',
        sku: 'SKU-OF-2',
        unit_price: '200.00',
        quantity: 1,
        line_total: '200.00',
      },
    ],
  };
  const uiInvoice = mapInvoiceDtoToUi(invoiceDto);

  const returnDto: InvoiceReturnDto = {
    id: 700,
    shop_id: 2,
    invoice_id: 50,
    invoice_number: 'INV-20261212-0050',
    customer_name: 'Ramesh Motors',
    return_type: 'partial',
    processed_by_user_id: 1,
    refund_amount: '236.00',
    balance_adjusted: '236.00',
    returned_at: '2026-12-12T07:00:00Z',
    notes: 'Damaged box',
    items: [
      {
        id: 901,
        shop_id: 2,
        invoice_id: 50,
        return_id: 700,
        invoice_item_id: 101,
        product_id: 5,
        quantity: 2,
        refund_amount: '236.00',
      },
    ],
  };
  const uiReturn = mapInvoiceReturnDtoToUi(returnDto);
  assert.equal(uiReturn.id, '700');
  assert.equal(uiReturn.invoiceNumber, 'INV-20261212-0050');
  assert.equal(uiReturn.totalUnits, 2);
  assert.equal(uiReturn.refundAmount, '236.00');
  assert.equal(uiReturn.balanceAdjusted, '236.00');

  const remaining = computeRemainingReturnQuantities(uiInvoice, [uiReturn]);
  assert.deepEqual(remaining, { '101': 1, '102': 1 });

  const fullPayload = buildCreateReturnRequest({
    mode: 'full',
    items: [
      { invoiceItemId: '101', quantity: 1, maxEligible: 1 },
      { invoiceItemId: '102', quantity: 1, maxEligible: 1 },
    ],
    restock: false,
    notes: '  Customer cancelled  ',
  });
  assert.deepEqual(fullPayload, {
    payload: { restock: false, notes: 'Customer cancelled' },
  });

  const partialPayload = buildCreateReturnRequest({
    mode: 'partial',
    items: [{ invoiceItemId: '101', quantity: 1, maxEligible: 1 }],
    restock: true,
    notes: '',
  });
  assert.deepEqual(partialPayload, {
    payload: {
      items: [{ invoice_item_id: 101, quantity: 1 }],
      restock: true,
      notes: null,
    },
  });

  // Reject invalid return inputs
  assert.ok('error' in buildCreateReturnRequest({ mode: 'full', items: [{ invoiceItemId: '101', quantity: 0, maxEligible: 0 }], restock: true }));
  assert.ok('error' in buildCreateReturnRequest({ mode: 'partial', items: [], restock: true }));
  assert.ok('error' in buildCreateReturnRequest({ mode: 'partial', items: [{ invoiceItemId: '101', quantity: 0, maxEligible: 1 }], restock: true }));
  assert.ok('error' in buildCreateReturnRequest({ mode: 'partial', items: [{ invoiceItemId: '101', quantity: 2, maxEligible: 1 }], restock: true }));
  assert.ok('error' in buildCreateReturnRequest({ mode: 'partial', items: [{ invoiceItemId: '101', quantity: 1, maxEligible: 1 }, { invoiceItemId: '101', quantity: 1, maxEligible: 1 }], restock: true }));
  assert.ok('error' in buildCreateReturnRequest({ mode: 'partial', items: [{ invoiceItemId: '101', quantity: 1, maxEligible: 1 }], restock: true, notes: 'x'.repeat(256) }));
});

test('Phase 3 dashboard export type respects Viewer restrictions and product export paginates from API', async () => {
  assert.equal(resolveDashboardExportType('Admin / Owner'), 'active_sales');
  assert.equal(resolveDashboardExportType('Viewer'), 'product_sales');

  const seenPages: number[] = [];
  const exported = await fetchAllActiveProductsForExport(async ({ page }) => {
    seenPages.push(page);
    return {
      items: [
        {
          id: page,
          shop_id: 7,
          name: `Part ${page}`,
          sku: `SKU-${page}`,
          barcode: `BC-${page}`,
          part_number: `PN-${page}`,
          brand: 'Bosch',
          category: 'Brakes',
          vehicle_make: 'Hyundai',
          vehicle_model: 'i20',
          vehicle_year: '2022',
          vehicle_variant: 'Sportz',
          rack_location: 'A1',
          cost_price: '100.00',
          selling_price: '150.00',
          stock: 5,
          min_stock: 2,
          description: null,
          image_url: null,
          is_active: true,
          created_at: null,
          updated_at: null,
        },
      ],
      pagination: { page, per_page: 100, total: 2, pages: 2, has_next: page < 2, has_prev: page > 1 },
    };
  });

  assert.deepEqual(seenPages, [1, 2]);
  assert.equal(exported.length, 2);

  const adminRows = formatProductExportRows(exported, true);
  assert.equal(adminRows[0].Cost, 100);
  assert.equal(adminRows[0].Price, 150);

  const billingRows = formatProductExportRows(exported, false);
  assert.equal('Cost' in billingRows[0], false);
  assert.equal(billingRows[0].Price, 150);
});

test('validateShopProfileForm validates maxBillingStaffDiscountPercent bounds and precision', () => {
  assert.equal(
    validateShopProfileForm({
      name: 'Apex Auto',
      gstin: '',
      phone: '',
      address: '',
      maxBillingStaffDiscountPercent: '25.5',
    }),
    null
  );
  assert.ok(
    validateShopProfileForm({
      name: 'Apex Auto',
      gstin: '',
      phone: '',
      address: '',
      maxBillingStaffDiscountPercent: '-1',
    })
  );
  assert.ok(
    validateShopProfileForm({
      name: 'Apex Auto',
      gstin: '',
      phone: '',
      address: '',
      maxBillingStaffDiscountPercent: '101',
    })
  );
  assert.ok(
    validateShopProfileForm({
      name: 'Apex Auto',
      gstin: '',
      phone: '',
      address: '',
      maxBillingStaffDiscountPercent: '12.345',
    })
  );
});

test('mapCustomerPaymentDtoToUi maps CustomerPaymentDto and allocations accurately', () => {
  const dto: CustomerPaymentDto = {
    id: 77,
    shop_id: 3,
    payment_number: 'PAY-2026-0007',
    customer_id: 19,
    amount: '600.00',
    payment_method: 'UPI',
    paid_at: '2026-12-15T10:30:00Z',
    notes: 'Partial settlement',
    created_by_user_id: 5,
    created_by_name: 'Asha',
    created_at: '2026-12-15T10:30:00Z',
    allocations: [
      { id: 101, invoice_id: 10, invoice_number: 'INV-10', allocated_amount: '400.00' },
      { id: 102, invoice_id: 11, invoice_number: null, allocated_amount: '200.00' },
    ],
  };

  const ui = mapCustomerPaymentDtoToUi(dto);
  assert.equal(ui.id, '77');
  assert.equal(ui.paymentNumber, 'PAY-2026-0007');
  assert.equal(ui.customerId, '19');
  assert.equal(ui.amount, '600.00');
  assert.equal(ui.paymentMethod, 'UPI');
  assert.equal(ui.paidAt, '2026-12-15T10:30:00Z');
  assert.equal(ui.createdByUserId, '5');
  assert.equal(ui.createdByName, 'Asha');
  assert.deepEqual(ui.allocations, [
    { id: '101', invoiceId: '10', invoiceNumber: 'INV-10', allocatedAmount: '400.00' },
    { id: '102', invoiceId: '11', invoiceNumber: null, allocatedAmount: '200.00' },
  ]);

  const walkinUi = mapCustomerPaymentDtoToUi({
    ...dto,
    customer_id: null,
    paid_at: null,
    created_at: '2026-12-15T11:00:00Z',
    created_by_user_id: null,
    created_by_name: null,
  });
  assert.equal(walkinUi.customerId, null);
  assert.equal(walkinUi.paidAt, '2026-12-15T11:00:00Z');
  assert.equal(walkinUi.createdByUserId, null);
});

test('buildCreateCustomerPaymentRequest validates amounts, methods, paise precision, and allocations', () => {
  // Valid split payment with floating-point trap values (0.10 + 0.20 === 0.30, 19.99)
  const valid = buildCreateCustomerPaymentRequest({
    amountInput: '20.29',
    paymentMethod: 'Card',
    notes: '  Paid via card  ',
    allocations: [
      { invoiceId: '1', invoiceNumber: 'INV-1', allocatedAmountInput: '0.1', balanceDue: '10.00' },
      { invoiceId: 2, invoiceNumber: 'INV-2', allocatedAmountInput: '0.20', balanceDue: '5.00' },
      { invoiceId: '3', invoiceNumber: 'INV-3', allocatedAmountInput: 19.99, balanceDue: '19.99' },
    ],
  });
  assert.ok('payload' in valid);
  assert.deepEqual(valid.payload, {
    amount: '20.29',
    payment_method: 'Card',
    notes: 'Paid via card',
    allocations: [
      { invoice_id: 1, allocated_amount: '0.10' },
      { invoice_id: 2, allocated_amount: '0.20' },
      { invoice_id: 3, allocated_amount: '19.99' },
    ],
  });

  // Paise helper edge cases
  assert.equal(parseMoneyToPaise('19.99'), 1999);
  assert.equal(parseMoneyToPaise('100.5'), 10050);
  assert.equal(parseMoneyToPaise('12.345'), null);
  assert.equal(parseMoneyToPaise('-10.00'), null);
  assert.equal(formatPaiseToMoney(1999), '19.99');
  assert.equal(formatPaiseToMoney(5), '0.05');

  // Invalid payment amounts
  assert.ok('error' in buildCreateCustomerPaymentRequest({
    amountInput: '0',
    paymentMethod: 'Cash',
    allocations: [{ invoiceId: '1', allocatedAmountInput: '0', balanceDue: '10.00' }],
  }));
  assert.ok('error' in buildCreateCustomerPaymentRequest({
    amountInput: '-50.00',
    paymentMethod: 'Cash',
    allocations: [{ invoiceId: '1', allocatedAmountInput: '50.00', balanceDue: '100.00' }],
  }));
  assert.ok('error' in buildCreateCustomerPaymentRequest({
    amountInput: '10.123',
    paymentMethod: 'Cash',
    allocations: [{ invoiceId: '1', allocatedAmountInput: '10.12', balanceDue: '100.00' }],
  }));

  // Invalid payment method (Credit not allowed for payment collection)
  const badMethod = buildCreateCustomerPaymentRequest({
    amountInput: '100.00',
    paymentMethod: 'Credit',
    allocations: [{ invoiceId: '1', allocatedAmountInput: '100.00', balanceDue: '100.00' }],
  });
  assert.ok('error' in badMethod);
  assert.match(badMethod.error, /Cash, UPI, or Card/);

  // Empty allocations
  const emptyAllocs = buildCreateCustomerPaymentRequest({
    amountInput: '100.00',
    paymentMethod: 'Cash',
    allocations: [],
  });
  assert.ok('error' in emptyAllocs);

  // Allocation total mismatch
  const mismatch = buildCreateCustomerPaymentRequest({
    amountInput: '100.00',
    paymentMethod: 'UPI',
    allocations: [{ invoiceId: '1', allocatedAmountInput: '99.99', balanceDue: '100.00' }],
  });
  assert.ok('error' in mismatch);
  assert.match(mismatch.error, /must exactly equal/);

  // Allocation exceeding invoice balanceDue
  const exceeds = buildCreateCustomerPaymentRequest({
    amountInput: '150.00',
    paymentMethod: 'Cash',
    allocations: [{ invoiceId: '1', invoiceNumber: 'INV-1', allocatedAmountInput: '150.00', balanceDue: '120.00' }],
  });
  assert.ok('error' in exceeds);
  assert.match(exceeds.error, /cannot exceed balance due/);
});

test('allocatePaymentFifo allocates oldest issued_at first in integer paise without exceeding due', () => {
  const invoices = [
    { id: '30', invoiceNumber: 'INV-30', issuedAt: '2026-12-10T10:00:00Z', balanceDue: '300.00', returnStatus: 'none' as const },
    { id: '10', invoiceNumber: 'INV-10', issuedAt: '2026-12-01T10:00:00Z', balanceDue: '19.99', returnStatus: 'partial' as const },
    { id: '20', invoiceNumber: 'INV-20', issuedAt: '2026-12-05T10:00:00Z', balanceDue: '500.00', returnStatus: 'full' as const },
    { id: '25', invoiceNumber: 'INV-25', issuedAt: '2026-12-06T10:00:00Z', balanceDue: '0.30', returnStatus: 'none' as const },
  ];

  // Total collectible = 19.99 (INV-10) + 0.30 (INV-25) + 300.00 (INV-30) = 320.29 (INV-20 skipped as full return)
  const partialFifo = allocatePaymentFifo(invoices, '120.29');
  assert.ok('allocations' in partialFifo);
  assert.deepEqual(partialFifo.allocations, [
    { invoiceId: '10', invoiceNumber: 'INV-10', allocatedAmount: '19.99', balanceDue: '19.99' },
    { invoiceId: '25', invoiceNumber: 'INV-25', allocatedAmount: '0.30', balanceDue: '0.30' },
    { invoiceId: '30', invoiceNumber: 'INV-30', allocatedAmount: '100.00', balanceDue: '300.00' },
  ]);
  assert.equal(partialFifo.allocatedTotal, '120.29');
  assert.equal(partialFifo.remainingUnallocated, '0.00');

  // Overpayment caps at collectible total and reports remainingUnallocated
  const overFifo = allocatePaymentFifo(invoices, '500.00');
  assert.ok('allocations' in overFifo);
  assert.equal(overFifo.allocatedTotal, '320.29');
  assert.equal(overFifo.remainingUnallocated, '179.71');

  // Invalid amount
  assert.ok('error' in allocatePaymentFifo(invoices, '0.00'));
});

test('computePaymentAllocationSummary and generateIdempotencyKey handle exact match, partial, over-allocation', () => {
  const exact = computePaymentAllocationSummary('320.29', ['19.99', '0.30', '300.00']);
  assert.equal(exact.paymentAmount, '320.29');
  assert.equal(exact.allocatedTotal, '320.29');
  assert.equal(exact.remainingUnallocated, '0.00');
  assert.equal(exact.isExactMatch, true);

  const partial = computePaymentAllocationSummary('500.00', ['200.00', '100.00']);
  assert.equal(partial.allocatedTotal, '300.00');
  assert.equal(partial.remainingUnallocated, '200.00');
  assert.equal(partial.isExactMatch, false);

  const over = computePaymentAllocationSummary('100.00', ['120.50']);
  assert.equal(over.allocatedTotal, '120.50');
  assert.equal(over.remainingUnallocated, '-20.50');
  assert.equal(over.isExactMatch, false);

  const k1 = generateIdempotencyKey();
  const k2 = generateIdempotencyKey();
  assert.ok(k1.length > 0 && k2.length > 0);
  assert.notEqual(k1, k2);
});

test('computeCombinedInvoiceTotalsPaise matches backend ROUND_HALF_UP GST and discount in integer paise', () => {
  // 102.78 * 1 -> 18.5004 GST -> rounds to 19.00 -> total 121.78
  const roundedUp = computeCombinedInvoiceTotalsPaise([{ unitPrice: '102.78', quantity: 1 }], 0);
  assert.ok('totalPaise' in roundedUp);
  assert.equal(roundedUp.subtotal, '102.78');
  assert.equal(roundedUp.tax, '19.00');
  assert.equal(roundedUp.total, '121.78');

  // 100.00 * 2 = 200.00, 12.5% discount = 25.00, net = 175.00, 18% GST = 31.50 -> rounds to 32.00 -> total 207.00
  const discounted = computeCombinedInvoiceTotalsPaise([{ unitPrice: '100.00', quantity: 2 }], '12.5');
  assert.ok('totalPaise' in discounted);
  assert.equal(discounted.subtotal, '200.00');
  assert.equal(discounted.discount, '25.00');
  assert.equal(discounted.tax, '32.00');
  assert.equal(discounted.total, '207.00');
});

test('buildCombinedCheckoutRequest validates multi-old allocations, partial new, sums, limits, and idempotency', () => {
  const valid = buildCombinedCheckoutRequest({
    customerId: '12',
    discountPercent: 5,
    maxDiscountPercent: 15,
    paymentMethod: 'UPI',
    totalTenderedInput: '600.00',
    notes: '  Settled old + partial new  ',
    items: [
      { productId: '5', quantity: 2 },
      { productId: 6, quantity: 1 },
    ],
    oldInvoiceAllocations: [
      { invoiceId: '41', invoiceNumber: 'INV-41', allocatedAmountInput: '250.00', balanceDue: '250.00', returnStatus: 'none' },
      { invoiceId: 42, invoiceNumber: 'INV-42', allocatedAmountInput: '150.00', balanceDue: '200.00', returnStatus: 'partial' },
    ],
    newInvoiceAllocatedAmountInput: '200.00',
    newInvoiceTotalPaise: 50000,
  });
  assert.ok('payload' in valid);
  assert.deepEqual(valid.payload, {
    customer_id: 12,
    discount_percent: 5,
    payment_method: 'UPI',
    total_tendered: '600.00',
    notes: 'Settled old + partial new',
    items: [
      { product_id: 5, quantity: 2 },
      { product_id: 6, quantity: 1 },
    ],
    old_invoice_allocations: [
      { invoice_id: 41, allocated_amount: '250.00' },
      { invoice_id: 42, allocated_amount: '150.00' },
    ],
    new_invoice_allocated_amount: '200.00',
  });

  // Allocation sum mismatch
  assert.ok(
    'error' in
      buildCombinedCheckoutRequest({
        customerId: '12',
        paymentMethod: 'Cash',
        totalTenderedInput: '600.00',
        items: [{ productId: '5', quantity: 1 }],
        oldInvoiceAllocations: [{ invoiceId: '41', allocatedAmountInput: '200.00', balanceDue: '250.00' }],
        newInvoiceAllocatedAmountInput: '300.00',
      })
  );

  // Duplicate old invoice allocation
  assert.ok(
    'error' in
      buildCombinedCheckoutRequest({
        customerId: '12',
        paymentMethod: 'Cash',
        totalTenderedInput: '200.00',
        items: [{ productId: '5', quantity: 1 }],
        oldInvoiceAllocations: [
          { invoiceId: '41', allocatedAmountInput: '100.00', balanceDue: '250.00' },
          { invoiceId: 41, allocatedAmountInput: '100.00', balanceDue: '250.00' },
        ],
        newInvoiceAllocatedAmountInput: '0.00',
      })
  );

  // Old allocation exceeding collectible balance
  assert.ok(
    'error' in
      buildCombinedCheckoutRequest({
        customerId: '12',
        paymentMethod: 'Cash',
        totalTenderedInput: '300.00',
        items: [{ productId: '5', quantity: 1 }],
        oldInvoiceAllocations: [{ invoiceId: '41', allocatedAmountInput: '300.00', balanceDue: '250.00' }],
        newInvoiceAllocatedAmountInput: '0.00',
      })
  );

  // New invoice allocation exceeding new invoice total
  assert.ok(
    'error' in
      buildCombinedCheckoutRequest({
        customerId: '12',
        paymentMethod: 'Cash',
        totalTenderedInput: '600.00',
        items: [{ productId: '5', quantity: 1 }],
        oldInvoiceAllocations: [],
        newInvoiceAllocatedAmountInput: '600.00',
        newInvoiceTotalPaise: 50000,
      })
  );

  // Invalid quantity & Credit payment method
  assert.ok(
    'error' in
      buildCombinedCheckoutRequest({
        customerId: '12',
        paymentMethod: 'Cash',
        totalTenderedInput: '100.00',
        items: [{ productId: '5', quantity: 0 }],
        oldInvoiceAllocations: [],
        newInvoiceAllocatedAmountInput: '100.00',
      })
  );
  assert.ok(
    'error' in
      buildCombinedCheckoutRequest({
        customerId: '12',
        paymentMethod: 'Credit',
        totalTenderedInput: '100.00',
        items: [{ productId: '5', quantity: 1 }],
        oldInvoiceAllocations: [],
        newInvoiceAllocatedAmountInput: '100.00',
      })
  );

  // Idempotency payload consistency & blocking modified retries
  const attempt = {
    userId: '1',
    shopId: '2',
    customerId: '12',
    idempotencyKey: 'cc-idem-1',
    payload: valid.payload,
    startedAtMs: Date.now(),
  };
  assert.equal(
    isSameCombinedCheckoutPayload(valid.payload, {
      ...valid.payload,
      items: [...valid.payload.items].reverse(),
      old_invoice_allocations: [...valid.payload.old_invoice_allocations].reverse(),
    }),
    true
  );
  assert.equal(
    canRetryCombinedCheckoutAttempt(attempt, valid.payload, { userId: '1', shopId: '2', customerId: '12' }).allowed,
    true
  );
  assert.equal(
    canRetryCombinedCheckoutAttempt(attempt, { ...valid.payload, discount_percent: 10 }, { userId: '1', shopId: '2', customerId: '12' }).allowed,
    false
  );
});

test('mapCombinedCheckoutResponseToUi maps invoice, payment, balance, and updatedInvoices', () => {
  const dto: CombinedCheckoutResponse = {
    invoice: {
      id: 99,
      shop_id: 2,
      invoice_number: 'INV-IDEM-1234',
      customer_id: 12,
      customer_name: 'Ramesh',
      customer_phone: '9000011111',
      issued_at: '2026-12-17T09:00:00Z',
      subtotal: '423.73',
      discount_amount: '0.00',
      tax_amount: '76.00',
      total_amount: '499.73',
      paid_amount: '200.00',
      balance_due: '299.73',
      payment_method: 'Cash',
      payment_status: 'partial',
      return_status: 'none',
      created_by_user_id: 1,
      created_at: '2026-12-17T09:00:00Z',
      items: [],
    },
    payment: {
      id: 55,
      shop_id: 2,
      payment_number: 'PAY-IDEM-1234',
      customer_id: 12,
      amount: '600.00',
      payment_method: 'Cash',
      paid_at: '2026-12-17T09:00:00Z',
      notes: 'Old + New',
      created_by_user_id: 1,
      created_by_name: 'Owner',
      created_at: '2026-12-17T09:00:00Z',
      allocations: [
        { id: 1, invoice_id: 41, invoice_number: 'INV-41', allocated_amount: '400.00' },
        { id: 2, invoice_id: 99, invoice_number: 'INV-IDEM-1234', allocated_amount: '200.00' },
      ],
    },
    customer_balance: '299.73',
    updated_invoices: [
      { id: 41, invoice_number: 'INV-41', paid_amount: '400.00', balance_due: '0.00', payment_status: 'paid' },
    ],
  };

  const ui = mapCombinedCheckoutResponseToUi(dto);
  assert.equal(ui.invoice.invoiceNumber, 'INV-IDEM-1234');
  assert.equal(ui.payment.paymentNumber, 'PAY-IDEM-1234');
  assert.equal(ui.payment.allocations.length, 2);
  assert.equal(ui.customerBalance, '299.73');
  assert.equal(ui.updatedInvoices[0].payment_status, 'paid');
});

test('computeAutoCombinedCheckoutAllocation handles Scenarios A–D, tie-breaking, returns, paise, and recalculation', () => {
  const twoOldInvoices = [
    { id: '20', invoiceNumber: 'INV-20', issuedAt: '2026-12-01T10:00:00Z', balanceDue: '200.00', returnStatus: 'none' as const },
    { id: '10', invoiceNumber: 'INV-10', issuedAt: '2026-12-01T10:00:00Z', balanceDue: '200.00', returnStatus: 'none' as const },
  ];

  // Scenario A: Old 1 = ₹200 (id 10), Old 2 = ₹200 (id 20), New = ₹600, Received = ₹500
  const scenA = computeAutoCombinedCheckoutAllocation(twoOldInvoices, 60000, '500');
  assert.deepEqual(scenA.oldAllocationsMap, { '10': '200.00', '20': '200.00' });
  assert.equal(scenA.oldAllocations[0].invoiceId, '10'); // tie-breaker id asc
  assert.equal(scenA.oldAllocations[1].invoiceId, '20');
  assert.equal(scenA.oldAllocatedTotalPaise, 40000);
  assert.equal(scenA.newInvoiceAllocatedPaise, 10000);
  assert.equal(scenA.newInvoiceAllocatedAmount, '100.00');
  assert.equal(scenA.remainingCombinedPaise, 50000);

  // Scenario B: Old dues ₹400, New purchase ₹600, Received ₹250
  const scenB = computeAutoCombinedCheckoutAllocation(twoOldInvoices, 60000, '250');
  assert.deepEqual(scenB.oldAllocationsMap, { '10': '200.00', '20': '50.00' });
  assert.equal(scenB.oldAllocatedTotalPaise, 25000);
  assert.equal(scenB.oldRemainingPaise, 15000);
  assert.equal(scenB.newInvoiceAllocatedPaise, 0);
  assert.equal(scenB.newInvoiceAllocatedAmount, '0.00');
  assert.equal(scenB.remainingCombinedPaise, 75000);

  // Scenario C: Old dues ₹400, New purchase ₹600, Received ₹900
  const scenC = computeAutoCombinedCheckoutAllocation(twoOldInvoices, 60000, '900');
  assert.deepEqual(scenC.oldAllocationsMap, { '10': '200.00', '20': '200.00' });
  assert.equal(scenC.oldAllocatedTotalPaise, 40000);
  assert.equal(scenC.oldRemainingPaise, 0);
  assert.equal(scenC.newInvoiceAllocatedPaise, 50000);
  assert.equal(scenC.newInvoiceRemainingPaise, 10000);
  assert.equal(scenC.remainingCombinedPaise, 10000);

  // Scenario D: No previous dues, New purchase ₹600, Received ₹300
  const scenD = computeAutoCombinedCheckoutAllocation([], 60000, '300');
  assert.deepEqual(scenD.oldAllocationsMap, {});
  assert.equal(scenD.oldAllocatedTotalPaise, 0);
  assert.equal(scenD.newInvoiceAllocatedPaise, 30000);
  assert.equal(scenD.newInvoiceRemainingPaise, 30000);

  // Partial payment of oldest invoice + exact paise + fully returned excluded
  const mixedInvoices = [
    { id: '1', invoiceNumber: 'INV-1', issuedAt: '2026-11-01T10:00:00Z', balanceDue: '150.00', returnStatus: 'full' as const },
    { id: '2', invoiceNumber: 'INV-2', issuedAt: '2026-11-05T10:00:00Z', balanceDue: '100.01', returnStatus: 'partial' as const },
    { id: '3', invoiceNumber: 'INV-3', issuedAt: '2026-11-10T10:00:00Z', balanceDue: '200.02', returnStatus: 'none' as const },
  ];
  const partialOldest = computeAutoCombinedCheckoutAllocation(mixedInvoices, 30003, '50.01');
  assert.deepEqual(partialOldest.oldAllocationsMap, { '2': '50.01' }); // INV-1 excluded
  assert.equal(partialOldest.oldDueTotalPaise, 30003);
  assert.equal(partialOldest.oldAllocatedTotalPaise, 5001);
  assert.equal(partialOldest.newInvoiceAllocatedPaise, 0);

  // Changing received amount recalculates cleanly (empty -> 0)
  const cleared = computeAutoCombinedCheckoutAllocation(mixedInvoices, 30003, '');
  assert.deepEqual(cleared.oldAllocationsMap, {});
  assert.equal(cleared.newInvoiceAllocatedAmount, '0.00');
  assert.equal(cleared.remainingCombinedPaise, 60006);

  // Retry after ambiguous failure preserves original payload & idempotency key
  const req = buildCombinedCheckoutRequest({
    customerId: '12',
    discountPercent: 0,
    paymentMethod: 'Cash',
    totalTenderedInput: '500.00',
    items: [{ productId: '5', quantity: 1 }],
    oldInvoiceAllocations: scenA.oldAllocations.map(a => ({
      invoiceId: a.invoiceId,
      invoiceNumber: a.invoiceNumber,
      allocatedAmountInput: a.allocatedAmount,
      balanceDue: a.balanceDue,
      returnStatus: 'none',
    })),
    newInvoiceAllocatedAmountInput: scenA.newInvoiceAllocatedAmount,
    newInvoiceTotalPaise: 60000,
  });
  assert.ok('payload' in req);
  const pendingAttempt = {
    userId: '1',
    shopId: '2',
    customerId: '12',
    idempotencyKey: 'idem-preserve-key',
    payload: req.payload,
    startedAtMs: Date.now(),
  };
  assert.equal(
    canRetryCombinedCheckoutAttempt(pendingAttempt, req.payload, {
      userId: '1',
      shopId: '2',
      customerId: '12',
    }).allowed,
    true
  );
  assert.equal(pendingAttempt.idempotencyKey, 'idem-preserve-key');
});

test('computeAutoCombinedCheckoutAllocation handles empty, zero, invalid, partial, exact, and excessive tender amounts', () => {
  const openOld = [
    { id: '10', invoiceNumber: 'INV-10', issuedAt: '2026-12-01T10:00:00Z', balanceDue: '118.00', returnStatus: 'none' as const },
  ];
  const newTotalPaise = 7100; // ₹71.00

  for (const blankOrBad of ['', '   ', '0', '0.00', '-10', 'abc']) {
    const res = computeAutoCombinedCheckoutAllocation(openOld, newTotalPaise, blankOrBad);
    assert.deepEqual(res.oldAllocationsMap, {});
    assert.equal(res.oldAllocatedTotalPaise, 0);
    assert.equal(res.newInvoiceAllocatedPaise, 0);
    assert.equal(res.newInvoiceAllocatedAmount, '0.00');
    assert.equal(res.remainingCombinedPaise, 18900);
    assert.equal(res.overpaymentPaise, 0);
  }

  // Partial tender ₹50 -> ₹50 to oldest invoice, ₹0 to new purchase
  const partial50 = computeAutoCombinedCheckoutAllocation(openOld, newTotalPaise, '50');
  assert.deepEqual(partial50.oldAllocationsMap, { '10': '50.00' });
  assert.equal(partial50.oldAllocatedTotalPaise, 5000);
  assert.equal(partial50.newInvoiceAllocatedPaise, 0);
  assert.equal(partial50.remainingCombinedPaise, 13900);

  // Exact tender ₹189 -> ₹118 to old, ₹71 to new, ₹0 still pending
  const exact189 = computeAutoCombinedCheckoutAllocation(openOld, newTotalPaise, '189');
  assert.deepEqual(exact189.oldAllocationsMap, { '10': '118.00' });
  assert.equal(exact189.newInvoiceAllocatedPaise, 7100);
  assert.equal(exact189.remainingCombinedPaise, 0);
  assert.equal(exact189.overpaymentPaise, 0);

  // Excessive tender ₹250 -> overpaymentPaise = ₹61, rejected by buildCombinedCheckoutRequest
  const excess250 = computeAutoCombinedCheckoutAllocation(openOld, newTotalPaise, '250');
  assert.equal(excess250.oldAllocatedTotalPaise, 11800);
  assert.equal(excess250.newInvoiceAllocatedPaise, 7100);
  assert.equal(excess250.overpaymentPaise, 6100);
  const rejected = buildCombinedCheckoutRequest({
    customerId: '12',
    discountPercent: 0,
    paymentMethod: 'Cash',
    totalTenderedInput: '250.00',
    items: [{ productId: '5', quantity: 1 }],
    oldInvoiceAllocations: excess250.oldAllocations.map(a => ({
      invoiceId: a.invoiceId,
      invoiceNumber: a.invoiceNumber,
      allocatedAmountInput: a.allocatedAmount,
      balanceDue: a.balanceDue,
      returnStatus: 'none',
    })),
    newInvoiceAllocatedAmountInput: excess250.newInvoiceAllocatedAmount,
    newInvoiceTotalPaise: newTotalPaise,
  });
  assert.ok('error' in rejected);
});

test('computeAutoCombinedCheckoutAllocation allocates ₹1, ₹50, ₹100, and ₹139 accurately across ₹139 multi-invoice dues', () => {
  const twoInvoices139 = [
    { id: '101', invoiceNumber: 'INV-101', issuedAt: '2026-12-01T10:00:00Z', balanceDue: '80.00', returnStatus: 'none' as const },
    { id: '102', invoiceNumber: 'INV-102', issuedAt: '2026-12-05T10:00:00Z', balanceDue: '59.00', returnStatus: 'none' as const },
  ];
  const newPurchasePaise = 7100; // ₹71.00

  // ₹1 received -> ₹1.00 to oldest invoice, ₹0.00 to new purchase, ₹209.00 still pending (₹138.00 old + ₹71.00 new)
  const r1 = computeAutoCombinedCheckoutAllocation(twoInvoices139, newPurchasePaise, '1');
  assert.deepEqual(r1.oldAllocationsMap, { '101': '1.00' });
  assert.equal(r1.oldAllocatedTotalPaise, 100);
  assert.equal(r1.newInvoiceAllocatedPaise, 0);
  assert.equal(r1.oldRemainingPaise, 13800);
  assert.equal(r1.remainingCombinedPaise, 20900);

  // ₹50 received -> ₹50.00 to oldest invoice, ₹0.00 to new purchase, ₹89.00 old remaining
  const r50 = computeAutoCombinedCheckoutAllocation(twoInvoices139, newPurchasePaise, '50');
  assert.deepEqual(r50.oldAllocationsMap, { '101': '50.00' });
  assert.equal(r50.oldAllocatedTotalPaise, 5000);
  assert.equal(r50.newInvoiceAllocatedPaise, 0);
  assert.equal(r50.oldRemainingPaise, 8900);
  assert.equal(r50.remainingCombinedPaise, 16000);

  // ₹100 received -> ₹80.00 to INV-101, ₹20.00 to INV-102, ₹0.00 to new purchase, ₹39.00 old remaining
  const r100 = computeAutoCombinedCheckoutAllocation(twoInvoices139, newPurchasePaise, '100');
  assert.deepEqual(r100.oldAllocationsMap, { '101': '80.00', '102': '20.00' });
  assert.equal(r100.oldAllocatedTotalPaise, 10000);
  assert.equal(r100.newInvoiceAllocatedPaise, 0);
  assert.equal(r100.oldRemainingPaise, 3900);

  // ₹139 received -> ₹80.00 to INV-101, ₹59.00 to INV-102, ₹0.00 to new purchase, ₹0.00 old remaining
  const r139 = computeAutoCombinedCheckoutAllocation(twoInvoices139, newPurchasePaise, '139');
  assert.deepEqual(r139.oldAllocationsMap, { '101': '80.00', '102': '59.00' });
  assert.equal(r139.oldAllocatedTotalPaise, 13900);
  assert.equal(r139.oldRemainingPaise, 0);
  assert.equal(r139.newInvoiceAllocatedPaise, 0);
  assert.equal(r139.remainingCombinedPaise, 7100);
});
