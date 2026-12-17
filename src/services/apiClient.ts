import type { SessionResponse } from '../types/auth';

export class ApiError extends Error {
  status: number;
  code: number;

  constructor(status: number, message: string, code?: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code ?? status;
  }
}

export interface ApiRequestOptions extends Omit<RequestInit, 'headers'> {
  headers?: Record<string, string>;
  auth?: boolean;
  csrf?: boolean;
  _retried?: boolean;
}

type SessionListener = {
  onRefreshed?: (session: SessionResponse) => void;
  onExpired?: () => void;
};

const API_BASE_URL = (
  (import.meta as { env?: { VITE_API_BASE_URL?: string } }).env?.VITE_API_BASE_URL ?? ''
).replace(/\/+$/, '');

// Access and CSRF tokens are kept strictly in JavaScript memory (never localStorage or sessionStorage).
let inMemoryAccessToken: string | null = null;
let inMemoryCsrfToken: string | null = null;
let refreshInFlight: Promise<SessionResponse | null> | null = null;
let sessionListener: SessionListener = {};

export function setSessionListener(listener: SessionListener): void {
  sessionListener = listener;
}

export function getAccessToken(): string | null {
  return inMemoryAccessToken;
}

export function readCsrfCookie(): string | null {
  if (typeof document === 'undefined' || !document.cookie) {
    return null;
  }
  const cookies = document.cookie.split(';');
  for (const part of cookies) {
    const trimmed = part.trim();
    if (trimmed.startsWith('csrf_token=')) {
      const raw = trimmed.slice('csrf_token='.length);
      try {
        return decodeURIComponent(raw) || null;
      } catch {
        return raw || null;
      }
    }
  }
  return null;
}

export function getCsrfToken(): string | null {
  return readCsrfCookie() ?? inMemoryCsrfToken;
}

export function setAuthTokens(accessToken: string | null, csrfToken: string | null): void {
  inMemoryAccessToken = accessToken;
  inMemoryCsrfToken = csrfToken;
}

export function clearAuthTokens(): void {
  inMemoryAccessToken = null;
  inMemoryCsrfToken = null;
}

function buildUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) {
    return path;
  }
  const normalized = path.startsWith('/') ? path : `/${path}`;
  return `${API_BASE_URL}${normalized}`;
}

async function parseErrorResponse(response: Response): Promise<ApiError> {
  let message = `Request failed with status ${response.status}.`;
  let code = response.status;
  try {
    const body = (await response.json()) as { error?: { code?: number; message?: string }; message?: string };
    if (body?.error?.message) {
      message = body.error.message;
      if (typeof body.error.code === 'number') {
        code = body.error.code;
      }
    } else if (body?.message) {
      message = body.message;
    }
  } catch {
    // Non-JSON error body
  }
  return new ApiError(response.status, message, code);
}

/**
 * Single-flight refresh helper: concurrent callers share one POST /api/auth/refresh request
 * so refresh-token rotation cannot race or trigger reuse detection.
 */
export async function refreshAccessSession(): Promise<SessionResponse | null> {
  if (refreshInFlight) {
    return refreshInFlight;
  }

  refreshInFlight = (async () => {
    const csrf = getCsrfToken();
    if (!csrf) {
      clearAuthTokens();
      sessionListener.onExpired?.();
      return null;
    }

    try {
      const response = await fetch(buildUrl('/api/auth/refresh'), {
        method: 'POST',
        credentials: 'include',
        headers: {
          'X-CSRF-Token': csrf,
        },
      });

      if (!response.ok) {
        clearAuthTokens();
        sessionListener.onExpired?.();
        return null;
      }

      const session = (await response.json()) as SessionResponse;
      setAuthTokens(session.access_token, session.csrf_token);
      sessionListener.onRefreshed?.(session);
      return session;
    } catch {
      clearAuthTokens();
      sessionListener.onExpired?.();
      return null;
    } finally {
      refreshInFlight = null;
    }
  })();

  return refreshInFlight;
}

export interface BlobDownloadResult {
  blob: Blob;
  filename: string | null;
  contentType: string | null;
}

function extractFilenameFromContentDisposition(header: string | null): string | null {
  if (!header) return null;
  const utf8Match = /filename\*\s*=\s*UTF-8''([^;]+)/i.exec(header);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim().replace(/^"|"$/g, ''));
    } catch {
      return utf8Match[1].trim().replace(/^"|"$/g, '');
    }
  }
  const plainMatch = /filename\s*=\s*"?([^";]+)"?/i.exec(header);
  return plainMatch?.[1]?.trim() || null;
}

async function executeAuthorizedFetch(path: string, options: ApiRequestOptions = {}): Promise<Response> {
  const { auth = true, csrf = false, _retried = false, headers = {}, body, ...rest } = options;

  const requestHeaders: Record<string, string> = { ...headers };
  if (body !== undefined && typeof body === 'string' && !requestHeaders['Content-Type']) {
    requestHeaders['Content-Type'] = 'application/json';
  }
  if (auth && inMemoryAccessToken) {
    requestHeaders['Authorization'] = `Bearer ${inMemoryAccessToken}`;
  }
  if (csrf) {
    const csrfToken = getCsrfToken();
    if (csrfToken) {
      requestHeaders['X-CSRF-Token'] = csrfToken;
    }
  }

  const response = await fetch(buildUrl(path), {
    ...rest,
    body,
    headers: requestHeaders,
    credentials: 'include',
  });

  if (response.status === 401 && auth && !_retried && !path.startsWith('/api/auth/refresh')) {
    const refreshed = await refreshAccessSession();
    if (refreshed?.access_token) {
      return executeAuthorizedFetch(path, {
        ...options,
        _retried: true,
      });
    }
    throw await parseErrorResponse(response);
  }

  // Ordinary 403 permission errors must NOT clear auth state or trigger logout.
  if (!response.ok) {
    throw await parseErrorResponse(response);
  }

  return response;
}

export async function apiRequest<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const response = await executeAuthorizedFetch(path, options);
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export async function apiDownloadBlob(
  path: string,
  options: ApiRequestOptions = {}
): Promise<BlobDownloadResult> {
  const response = await executeAuthorizedFetch(path, {
    method: 'GET',
    ...options,
  });
  const blob = await response.blob();
  return {
    blob,
    filename: extractFilenameFromContentDisposition(response.headers.get('Content-Disposition')),
    contentType: response.headers.get('Content-Type'),
  };
}
