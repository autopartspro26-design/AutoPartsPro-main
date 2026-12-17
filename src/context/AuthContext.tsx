import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react';
import {
  ApiError,
  clearAuthTokens,
  getCsrfToken,
  setAuthTokens,
  setSessionListener,
} from '../services/apiClient';
import { authService } from '../services/authService';
import type {
  AuthShop,
  AuthStatus,
  AuthUser,
  BackendRole,
  LoginResponse,
  RegisterRequest,
  RegisterResponse,
  ResendVerificationResponse,
  SelectShopResponse,
  SessionResponse,
  VerifyEmailResponse,
} from '../types/auth';

export interface AuthContextValue {
  accessToken: string | null;
  csrfToken: string | null;
  user: AuthUser | null;
  shop: AuthShop | null;
  role: BackendRole | null;
  status: AuthStatus;
  preAuthToken: string | null;
  availableShops: Array<{ id: number; name: string; role: BackendRole }>;
  login: (email: string, password: string) => Promise<LoginResponse>;
  selectShop: (preAuthToken: string, shopId: number) => Promise<SelectShopResponse>;
  createSession: (handoffToken: string) => Promise<SessionResponse>;
  restoreSession: () => Promise<boolean>;
  register: (payload: RegisterRequest) => Promise<RegisterResponse>;
  verifyEmail: (email: string, otp: string) => Promise<VerifyEmailResponse>;
  resendVerification: (email: string) => Promise<ResendVerificationResponse>;
  logout: () => Promise<void>;
  logoutAll: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [accessToken, setAccessToken] = useState<string | null>(null);
  const [csrfToken, setCsrfToken] = useState<string | null>(null);
  const [user, setUser] = useState<AuthUser | null>(null);
  const [shop, setShop] = useState<AuthShop | null>(null);
  const [role, setRole] = useState<BackendRole | null>(null);
  const [status, setStatus] = useState<AuthStatus>('loading');
  const [preAuthToken, setPreAuthToken] = useState<string | null>(null);
  const [availableShops, setAvailableShops] = useState<
    Array<{ id: number; name: string; role: BackendRole }>
  >([]);

  const applySession = useCallback((session: SessionResponse) => {
    setAuthTokens(session.access_token, session.csrf_token);
    setAccessToken(session.access_token);
    setCsrfToken(session.csrf_token);
    setUser(session.user);
    setShop(session.shop);
    setRole(session.role);
    setPreAuthToken(null);
    setAvailableShops([]);
    setStatus('authenticated');
  }, []);

  const clearAuthState = useCallback(() => {
    clearAuthTokens();
    setAccessToken(null);
    setCsrfToken(null);
    setUser(null);
    setShop(null);
    setRole(null);
    setPreAuthToken(null);
    setAvailableShops([]);
    setStatus('unauthenticated');
  }, []);

  useEffect(() => {
    setSessionListener({
      onRefreshed: applySession,
      onExpired: clearAuthState,
    });
    return () => {
      setSessionListener({});
    };
  }, [applySession, clearAuthState]);

  const restoreSession = useCallback(async (): Promise<boolean> => {
    const existingCsrf = getCsrfToken();
    if (!existingCsrf) {
      clearAuthState();
      return false;
    }

    setStatus('loading');
    const session = await authService.refreshSession();
    if (!session) {
      clearAuthState();
      return false;
    }

    try {
      const me = await authService.getMe();
      setUser(me.user);
      setShop(me.shop);
      setRole(me.role);
      setAccessToken(session.access_token);
      setCsrfToken(session.csrf_token);
      setStatus('authenticated');
      return true;
    } catch {
      clearAuthState();
      return false;
    }
  }, [clearAuthState]);

  useEffect(() => {
    void restoreSession();
  }, [restoreSession]);

  const login = useCallback(async (email: string, password: string): Promise<LoginResponse> => {
    const res = await authService.login(email, password);
    setPreAuthToken(res.pre_auth_token);
    setAvailableShops(res.shops);
    setStatus('pre_auth');
    return res;
  }, []);

  const selectShop = useCallback(
    async (token: string, shopId: number): Promise<SelectShopResponse> => {
      return authService.selectShop(token, shopId);
    },
    []
  );

  const createSession = useCallback(
    async (handoffToken: string): Promise<SessionResponse> => {
      const session = await authService.createSession(handoffToken);
      applySession(session);
      return session;
    },
    [applySession]
  );

  const register = useCallback((payload: RegisterRequest): Promise<RegisterResponse> => {
    return authService.register(payload);
  }, []);

  const verifyEmail = useCallback(
    async (email: string, otp: string): Promise<VerifyEmailResponse> => {
      const res = await authService.verifyEmail(email, otp);
      if (res.pre_auth_token && res.shops && res.shops.length === 1) {
        const sel = await authService.selectShop(res.pre_auth_token, res.shops[0].id);
        const session = await authService.createSession(sel.handoff_token);
        applySession(session);
      } else if (res.pre_auth_token && res.shops && res.shops.length > 1) {
        setPreAuthToken(res.pre_auth_token);
        setAvailableShops(res.shops);
        setStatus('pre_auth');
      }
      return res;
    },
    [applySession]
  );

  const resendVerification = useCallback((email: string): Promise<ResendVerificationResponse> => {
    return authService.resendVerification(email);
  }, []);

  const logout = useCallback(async (): Promise<void> => {
    try {
      await authService.logout();
      clearAuthState();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearAuthState();
        return;
      }
      throw err;
    }
  }, [clearAuthState]);

  const logoutAll = useCallback(async (): Promise<void> => {
    try {
      await authService.logoutAll();
      clearAuthState();
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        clearAuthState();
        return;
      }
      throw err;
    }
  }, [clearAuthState]);

  const value = useMemo<AuthContextValue>(
    () => ({
      accessToken,
      csrfToken,
      user,
      shop,
      role,
      status,
      preAuthToken,
      availableShops,
      login,
      selectShop,
      createSession,
      restoreSession,
      register,
      verifyEmail,
      resendVerification,
      logout,
      logoutAll,
    }),
    [
      accessToken,
      csrfToken,
      user,
      shop,
      role,
      status,
      preAuthToken,
      availableShops,
      login,
      selectShop,
      createSession,
      restoreSession,
      register,
      verifyEmail,
      resendVerification,
      logout,
      logoutAll,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error('useAuth must be used within an AuthProvider.');
  }
  return ctx;
}
