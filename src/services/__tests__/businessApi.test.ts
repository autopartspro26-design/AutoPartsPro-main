import assert from 'node:assert/strict';
import test from 'node:test';

import {
  ApiError,
  apiDownloadBlob,
  clearAuthTokens,
  setAuthTokens,
  setSessionListener,
} from '../apiClient';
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
} from '../businessApi';

function setupGlobals(cookie = 'csrf_token=csrf-test') {
  (globalThis as Record<string, unknown>).document = { cookie };
}

test('businessApi encodes paths, query parameters, methods, and payloads accurately', async () => {
  setupGlobals();
  setAuthTokens('jwt-biz-1', 'csrf-test');

  const seen: Array<{ url: string; method: string; body: unknown; auth: string | undefined; credentials: RequestCredentials | undefined }> = [];
  (globalThis as Record<string, unknown>).fetch = async (url: string, init: RequestInit) => {
    const hdrs = (init.headers ?? {}) as Record<string, string>;
    seen.push({
      url,
      method: init.method || 'GET',
      body: typeof init.body === 'string' ? JSON.parse(init.body) : init.body,
      auth: hdrs['Authorization'],
      credentials: init.credentials,
    });
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  await shopApi.getProfile();
  await shopApi.updateProfile({ name: 'Apex Spares', phone: '9876543210' });
  await productsApi.list({ q: 'brake & pad', category: 'Brakes', page: 2, per_page: 10 });
  await productsApi.lookupByCode('SKU/01');
  await productsApi.deactivate(12);
  await staffApi.list();
  await staffApi.createInvitation({ email: 'a@b.com', name: 'Staff A', role: 'Admin' });
  await customersApi.create({ name: 'Buyer', phone: '9000011111' });
  await suppliersApi.list({ q: 'Bosch' });
  await inventoryApi.createAdjustment({ product_id: 5, quantity: -2, reason: 'Damaged' });
  await purchasesApi.create({ supplier_id: 3, items: [{ product_id: 5, quantity: 4 }] });
  await invoicesApi.create({ payment_method: 'Cash', items: [{ product_id: 5, quantity: 1 }] });
  await returnsApi.createForInvoice(99, { restock: true, notes: 'Unused' });
  await dashboardApi.getSummary('week');
  await reportsApi.getPeriodReport({ scope: 'six_month', key: '2026-H1', page: 1, per_page: 50 });
  await archivesApi.create({ period_key: '2025-H2', confirm_review: true });
  await activityApi.list({ event_type: 'invoice_created', q: 'INV-1' });

  assert.equal(seen[0].url, '/api/shop');
  assert.equal(seen[0].method, 'GET');
  assert.equal(seen[0].auth, 'Bearer jwt-biz-1');
  assert.equal(seen[0].credentials, 'include');

  assert.equal(seen[1].method, 'PATCH');
  assert.deepEqual(seen[1].body, { name: 'Apex Spares', phone: '9876543210' });

  assert.equal(seen[2].url, '/api/products?q=brake+%26+pad&category=Brakes&page=2&per_page=10');
  assert.equal(seen[3].url, '/api/products/lookup?code=SKU%2F01');
  assert.equal(seen[4].url, '/api/products/12');
  assert.equal(seen[4].method, 'DELETE');
  assert.equal(seen[6].url, '/api/staff/invitations');
  assert.equal(seen[9].url, '/api/inventory/adjustments');
  assert.equal(seen[12].url, '/api/invoices/99/returns');
  assert.equal(seen[13].url, '/api/dashboard?period=week');
  assert.equal(seen[14].url, '/api/reports/period?scope=six_month&key=2026-H1&page=1&per_page=50');
  assert.equal(seen[15].url, '/api/archives');
  assert.equal(seen[16].url, '/api/activity-logs?event_type=invoice_created&q=INV-1');
});

test('businessApi preserves 400, 403, 404, 409, and 429 backend errors', async () => {
  setupGlobals();
  setAuthTokens('jwt-biz-1', 'csrf-test');

  for (const status of [400, 403, 404, 409, 429]) {
    (globalThis as Record<string, unknown>).fetch = async () =>
      new Response(JSON.stringify({ error: { code: status, message: `Err ${status}` } }), {
        status,
        headers: { 'Content-Type': 'application/json' },
      });

    await assert.rejects(
      () => productsApi.list(),
      (err: unknown) => err instanceof ApiError && err.status === status && err.message === `Err ${status}`
    );
  }
});

test('apiDownloadBlob extracts Content-Disposition filenames and handles 401 single-flight refresh', async () => {
  setupGlobals('csrf_token=csrf-dl');
  setAuthTokens('expired-jwt', 'csrf-dl');

  let refreshCount = 0;
  let downloadAttempts = 0;
  (globalThis as Record<string, unknown>).fetch = async (url: string, init: RequestInit) => {
    const hdrs = (init.headers ?? {}) as Record<string, string>;
    if (url.endsWith('/api/auth/refresh')) {
      refreshCount += 1;
      await new Promise(r => setTimeout(r, 10));
      return new Response(
        JSON.stringify({
          access_token: 'fresh-dl-jwt',
          expires_in_seconds: 900,
          csrf_token: 'csrf-dl-2',
          user: { id: 1, full_name: 'Owner', email: 'o@shop.local' },
          shop: { id: 1, name: 'Shop' },
          role: 'Shop Owner',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }

    downloadAttempts += 1;
    assert.equal(init.credentials, 'include');
    if (hdrs['Authorization'] === 'Bearer expired-jwt') {
      return new Response(JSON.stringify({ error: { code: 401, message: 'Expired' } }), { status: 401 });
    }
    assert.equal(hdrs['Authorization'], 'Bearer fresh-dl-jwt');

    if (url.includes('/api/reports/export')) {
      return new Response('\ufeffCol\nVal\n', {
        status: 200,
        headers: {
          'Content-Type': 'text/csv; charset=utf-8',
          'Content-Disposition': 'attachment; filename="reconciliation_2026-H1.csv"',
        },
      });
    }
    return new Response(JSON.stringify({ schema_version: 'autoparts-pro-backup-v1' }), {
      status: 200,
      headers: {
        'Content-Type': 'application/json',
        'Content-Disposition': "attachment; filename*=UTF-8''autoparts_backup_2025-H2.json",
      },
    });
  };

  // Concurrent 401 downloads share ONE refresh call and retry once each
  const [csvRes, jsonRes] = await Promise.all([
    reportsApi.exportCsv({ type: 'reconciliation', scope: 'six_month', key: '2026-H1' }),
    archivesApi.downloadBackup(7),
  ]);

  assert.equal(refreshCount, 1);
  assert.equal(downloadAttempts, 4); // 2 initial 401s + 2 single retries
  assert.equal(csvRes.filename, 'reconciliation_2026-H1.csv');
  assert.equal(jsonRes.filename, 'autoparts_backup_2025-H2.json');
  assert.ok(csvRes.blob.size > 0);
  assert.ok(jsonRes.blob.size > 0);

  // Refresh failure on download propagates 401 without looping
  let failCalls = 0;
  setSessionListener({ onExpired: () => clearAuthTokens() });
  (globalThis as Record<string, unknown>).fetch = async () => {
    failCalls += 1;
    return new Response(JSON.stringify({ error: { code: 401, message: 'Unauthorized' } }), { status: 401 });
  };

  await assert.rejects(
    () => apiDownloadBlob('/api/reports/export?type=gross_profit'),
    (err: unknown) => err instanceof ApiError && err.status === 401
  );
  assert.equal(failCalls, 2); // 1 download + 1 refresh
  setSessionListener({});
});

test('apiDownloadBlob preserves 403/404/500 errors and handles Content-Disposition edge cases', async () => {
  setupGlobals('csrf_token=csrf-edge');
  setAuthTokens('jwt-edge', 'csrf-edge');

  for (const status of [403, 404, 500]) {
    (globalThis as Record<string, unknown>).fetch = async () =>
      new Response(JSON.stringify({ error: { code: status, message: `Download error ${status}` } }), {
        status,
        headers: { 'Content-Type': 'application/json' },
      });

    await assert.rejects(
      () => apiDownloadBlob('/api/reports/export?type=active_sales'),
      (err: unknown) =>
        err instanceof ApiError &&
        err.status === status &&
        err.code === status &&
        err.message === `Download error ${status}`
    );
  }

  // Missing Content-Disposition -> filename: null
  (globalThis as Record<string, unknown>).fetch = async () =>
    new Response('a,b\n1,2\n', { status: 200, headers: { 'Content-Type': 'text/csv' } });
  const noHeader = await apiDownloadBlob('/api/reports/export?type=gross_profit');
  assert.equal(noHeader.filename, null);

  // Unquoted filename=file.csv
  (globalThis as Record<string, unknown>).fetch = async () =>
    new Response('a,b\n1,2\n', {
      status: 200,
      headers: { 'Content-Type': 'text/csv', 'Content-Disposition': 'attachment; filename=file.csv' },
    });
  const unquoted = await apiDownloadBlob('/api/reports/export?type=gross_profit');
  assert.equal(unquoted.filename, 'file.csv');

  // Malformed UTF-8 percent-encoding safely falls back without throwing
  (globalThis as Record<string, unknown>).fetch = async () =>
    new Response('a,b\n1,2\n', {
      status: 200,
      headers: {
        'Content-Type': 'text/csv',
        'Content-Disposition': "attachment; filename*=UTF-8''%E0%A4%A",
      },
    });
  const malformed = await apiDownloadBlob('/api/reports/export?type=gross_profit');
  assert.equal(malformed.filename, '%E0%A4%A');
});

test('customerPaymentsApi encodes GET pagination, POST payload, and Idempotency-Key header', async () => {
  setupGlobals('csrf_token=csrf-pay');
  setAuthTokens('jwt-pay-1', 'csrf-pay');

  const seen: Array<{ url: string; method: string; headers: Record<string, string>; body: unknown }> = [];
  (globalThis as Record<string, unknown>).fetch = async (url: string, init: RequestInit) => {
    seen.push({
      url,
      method: init.method || 'GET',
      headers: (init.headers ?? {}) as Record<string, string>,
      body: typeof init.body === 'string' ? JSON.parse(init.body) : init.body,
    });
    return new Response(JSON.stringify({ ok: true }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  await customerPaymentsApi.list(42, { page: 2, per_page: 25 });
  await customerPaymentsApi.create(
    42,
    {
      amount: '600.00',
      payment_method: 'UPI',
      notes: 'Settled 2 invoices',
      allocations: [
        { invoice_id: 10, allocated_amount: '400.00' },
        { invoice_id: 11, allocated_amount: '200.00' },
      ],
    },
    '  idem-key-123  '
  );
  await customerPaymentsApi.create(42, {
    amount: '100.00',
    payment_method: 'Cash',
    allocations: [{ invoice_id: 12, allocated_amount: '100.00' }],
  });

  assert.equal(seen[0].url, '/api/customers/42/payments?page=2&per_page=25');
  assert.equal(seen[0].method, 'GET');

  assert.equal(seen[1].url, '/api/customers/42/payments');
  assert.equal(seen[1].method, 'POST');
  assert.equal(seen[1].headers['Idempotency-Key'], 'idem-key-123');
  assert.equal(seen[1].headers['Authorization'], 'Bearer jwt-pay-1');
  assert.deepEqual(seen[1].body, {
    amount: '600.00',
    payment_method: 'UPI',
    notes: 'Settled 2 invoices',
    allocations: [
      { invoice_id: 10, allocated_amount: '400.00' },
      { invoice_id: 11, allocated_amount: '200.00' },
    ],
  });

  assert.equal(seen[2].url, '/api/customers/42/payments');
  assert.equal('Idempotency-Key' in seen[2].headers, false);
});

test('invoicesApi.combinedCheckout sends POST /api/invoices/combined-checkout with required Idempotency-Key', async () => {
  setupGlobals('csrf_token=csrf-cc');
  setAuthTokens('jwt-cc-1', 'csrf-cc');

  const seen: Array<{ url: string; method: string; headers: Record<string, string>; body: unknown }> = [];
  (globalThis as Record<string, unknown>).fetch = async (url: string, init: RequestInit) => {
    seen.push({
      url,
      method: init.method || 'GET',
      headers: (init.headers ?? {}) as Record<string, string>,
      body: typeof init.body === 'string' ? JSON.parse(init.body) : init.body,
    });
    return new Response(JSON.stringify({ ok: true }), {
      status: 201,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  await invoicesApi.combinedCheckout(
    {
      customer_id: 12,
      discount_percent: 5,
      payment_method: 'UPI',
      total_tendered: '600.00',
      notes: 'Old + New',
      items: [{ product_id: 5, quantity: 2 }],
      old_invoice_allocations: [{ invoice_id: 41, allocated_amount: '400.00' }],
      new_invoice_allocated_amount: '200.00',
    },
    '  cc-idem-key-1  '
  );

  assert.equal(seen.length, 1);
  assert.equal(seen[0].url, '/api/invoices/combined-checkout');
  assert.equal(seen[0].method, 'POST');
  assert.equal(seen[0].headers['Idempotency-Key'], 'cc-idem-key-1');
  assert.equal(seen[0].headers['Authorization'], 'Bearer jwt-cc-1');
  assert.deepEqual(seen[0].body, {
    customer_id: 12,
    discount_percent: 5,
    payment_method: 'UPI',
    total_tendered: '600.00',
    notes: 'Old + New',
    items: [{ product_id: 5, quantity: 2 }],
    old_invoice_allocations: [{ invoice_id: 41, allocated_amount: '400.00' }],
    new_invoice_allocated_amount: '200.00',
  });

  // Empty Idempotency-Key is rejected client-side without calling fetch
  await assert.rejects(
    () =>
      invoicesApi.combinedCheckout(
        {
          customer_id: 12,
          payment_method: 'Cash',
          total_tendered: '100.00',
          items: [{ product_id: 5, quantity: 1 }],
          old_invoice_allocations: [],
          new_invoice_allocated_amount: '100.00',
        },
        '   '
      ),
    /Idempotency-Key is required/
  );
  assert.equal(seen.length, 1);
});
