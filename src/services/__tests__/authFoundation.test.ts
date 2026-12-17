import assert from 'node:assert/strict';
import test from 'node:test';

import { formatBackendRoleLabel, mapBackendRoleToFrontendRole } from '../../types/auth';
import {
  ApiError,
  apiRequest,
  clearAuthTokens,
  getAccessToken,
  getCsrfToken,
  setAuthTokens,
  setSessionListener,
} from '../apiClient';
import { authService } from '../authService';

function setupGlobals(initialCookie = '') {
  const localData = new Map<string, string>();
  const sessionData = new Map<string, string>();

  const makeStorage = (map: Map<string, string>) => ({
    getItem: (k: string) => (map.has(k) ? map.get(k)! : null),
    setItem: (k: string, v: string) => {
      map.set(k, String(v));
    },
    removeItem: (k: string) => {
      map.delete(k);
    },
    clear: () => map.clear(),
    get length() {
      return map.size;
    },
    key: (i: number) => Array.from(map.keys())[i] ?? null,
  });

  (globalThis as Record<string, unknown>).document = { cookie: initialCookie };
  (globalThis as Record<string, unknown>).localStorage = makeStorage(localData);
  (globalThis as Record<string, unknown>).sessionStorage = makeStorage(sessionData);

  return { localData, sessionData };
}

test('credentials include, CSRF cookie header, and no token persistence in storage', async () => {
  const { localData, sessionData } = setupGlobals('csrf_token=csrf-from-cookie');
  clearAuthTokens();

  const calls: Array<{ url: string; init: RequestInit }> = [];
  (globalThis as Record<string, unknown>).fetch = async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    if (url.endsWith('/api/auth/session')) {
      return new Response(
        JSON.stringify({
          access_token: 'jwt-1',
          expires_in_seconds: 900,
          csrf_token: 'csrf-1',
          user: { id: 1, full_name: 'Owner', email: 'o@shop.local' },
          shop: { id: 10, name: 'Alpha' },
          role: 'Shop Owner',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    return new Response(JSON.stringify({ status: 'logged_out' }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  const session = await authService.createSession('handoff-1');
  assert.equal(session.access_token, 'jwt-1');
  assert.equal(getAccessToken(), 'jwt-1');
  assert.equal(localData.size, 0);
  assert.equal(sessionData.size, 0);

  await authService.logout();
  assert.equal(getAccessToken(), null);
  assert.equal(calls.length, 2);
  assert.equal(calls[0].init.credentials, 'include');
  assert.equal(calls[1].init.credentials, 'include');
  assert.equal((calls[1].init.headers as Record<string, string>)['X-CSRF-Token'], 'csrf-from-cookie');
});

test('concurrent 401 requests share a single refresh and retry once', async () => {
  setupGlobals('csrf_token=csrf-init');
  setAuthTokens('expired-jwt', 'csrf-init');

  let refreshCount = 0;
  const authHeadersSeen: string[] = [];

  (globalThis as Record<string, unknown>).fetch = async (url: string, init: RequestInit) => {
    const hdrs = (init.headers ?? {}) as Record<string, string>;
    if (url.endsWith('/api/auth/refresh')) {
      refreshCount += 1;
      await new Promise(r => setTimeout(r, 10));
      return new Response(
        JSON.stringify({
          access_token: 'fresh-jwt',
          expires_in_seconds: 900,
          csrf_token: 'csrf-2',
          user: { id: 1, full_name: 'Owner', email: 'o@shop.local' },
          shop: { id: 10, name: 'Alpha' },
          role: 'Admin',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      );
    }
    authHeadersSeen.push(hdrs['Authorization'] || '');
    if (hdrs['Authorization'] === 'Bearer expired-jwt') {
      return new Response(JSON.stringify({ error: { code: 401, message: 'Expired' } }), { status: 401 });
    }
    return new Response(JSON.stringify({ ok: true, url }), { status: 200 });
  };

  const [r1, r2] = await Promise.all([
    apiRequest<{ ok: boolean }>('/api/products'),
    apiRequest<{ ok: boolean }>('/api/dashboard'),
  ]);
  assert.equal(r1.ok, true);
  assert.equal(r2.ok, true);
  assert.equal(refreshCount, 1);
  assert.deepEqual(authHeadersSeen, [
    'Bearer expired-jwt',
    'Bearer expired-jwt',
    'Bearer fresh-jwt',
    'Bearer fresh-jwt',
  ]);
});

test('refresh failure does not loop and 403 does not log out', async () => {
  setupGlobals('csrf_token=csrf-init');
  setAuthTokens('jwt-valid', 'csrf-init');

  let expiredCalled = 0;
  setSessionListener({
    onExpired: () => {
      expiredCalled += 1;
    },
  });

  // 403 must NOT refresh or clear tokens
  (globalThis as Record<string, unknown>).fetch = async () =>
    new Response(JSON.stringify({ error: { code: 403, message: 'Forbidden' } }), { status: 403 });

  await assert.rejects(() => apiRequest('/api/archives', { method: 'POST' }), (err: unknown) => {
    return err instanceof ApiError && err.status === 403;
  });
  assert.equal(getAccessToken(), 'jwt-valid');
  assert.equal(expiredCalled, 0);

  // 401 followed by 401 on /refresh must stop after 1 refresh attempt (no infinite loop)
  let calls = 0;
  (globalThis as Record<string, unknown>).fetch = async () => {
    calls += 1;
    return new Response(JSON.stringify({ error: { code: 401, message: 'Unauthorized' } }), { status: 401 });
  };

  await assert.rejects(() => apiRequest('/api/products'), (err: unknown) => {
    return err instanceof ApiError && err.status === 401;
  });
  assert.equal(calls, 2); // 1 original + 1 refresh
  assert.equal(getAccessToken(), null);
  assert.equal(expiredCalled, 1);
  setSessionListener({});
});

test('session restoration after reload and role mapping', async () => {
  setupGlobals('csrf_token=cookie-after-reload');
  clearAuthTokens();
  assert.equal(getCsrfToken(), 'cookie-after-reload');

  (globalThis as Record<string, unknown>).fetch = async (url: string) => {
    if (url.endsWith('/api/auth/refresh')) {
      return new Response(
        JSON.stringify({
          access_token: 'restored-jwt',
          expires_in_seconds: 900,
          csrf_token: 'csrf-new',
          user: { id: 2, full_name: 'Staff', email: 's@shop.local' },
          shop: { id: 10, name: 'Alpha' },
          role: 'Viewer',
        }),
        { status: 200 }
      );
    }
    return new Response(
      JSON.stringify({
        user: { id: 2, full_name: 'Staff', email: 's@shop.local' },
        shop: { id: 10, name: 'Alpha' },
        role: 'Viewer',
      }),
      { status: 200 }
    );
  };

  const session = await authService.refreshSession();
  assert.equal(session?.access_token, 'restored-jwt');
  const me = await authService.getMe();
  assert.equal(me.role, 'Viewer');

  assert.equal(mapBackendRoleToFrontendRole('Shop Owner'), 'Admin / Owner');
  assert.equal(mapBackendRoleToFrontendRole('Admin'), 'Admin / Owner');
  assert.equal(mapBackendRoleToFrontendRole('Billing Staff'), 'Billing Staff');
  assert.equal(mapBackendRoleToFrontendRole('Viewer'), 'Viewer');

  assert.equal(formatBackendRoleLabel('Shop Owner'), 'Admin / Owner');
  assert.equal(formatBackendRoleLabel('Admin'), 'Admin');
  assert.equal(formatBackendRoleLabel('Billing Staff'), 'Billing Staff');
  assert.equal(formatBackendRoleLabel('Viewer'), 'Viewer');
});

test('logout and logoutAll propagate network/500 failures without clearing tokens', async () => {
  setupGlobals('csrf_token=csrf-live');
  setAuthTokens('live-jwt', 'csrf-live');

  (globalThis as Record<string, unknown>).fetch = async () =>
    new Response(JSON.stringify({ error: { code: 500, message: 'Server error' } }), { status: 500 });

  await assert.rejects(() => authService.logout(), (err: unknown) => err instanceof ApiError && err.status === 500);
  assert.equal(getAccessToken(), 'live-jwt');

  await assert.rejects(() => authService.logoutAll(), (err: unknown) => err instanceof ApiError && err.status === 500);
  assert.equal(getAccessToken(), 'live-jwt');
});
