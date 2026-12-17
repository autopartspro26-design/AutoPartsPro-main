import type {
  LoginResponse,
  MeResponse,
  RegisterRequest,
  RegisterResponse,
  ResendVerificationResponse,
  SelectShopResponse,
  SessionResponse,
  VerifyEmailResponse,
} from '../types/auth';
import { apiRequest, clearAuthTokens, refreshAccessSession, setAuthTokens } from './apiClient';

export const authService = {
  register(payload: RegisterRequest): Promise<RegisterResponse> {
    return apiRequest<RegisterResponse>('/api/auth/register', {
      method: 'POST',
      auth: false,
      body: JSON.stringify(payload),
    });
  },

  verifyEmail(email: string, otp: string): Promise<VerifyEmailResponse> {
    return apiRequest<VerifyEmailResponse>('/api/auth/verify-email', {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ email, otp }),
    });
  },

  resendVerification(email: string): Promise<ResendVerificationResponse> {
    return apiRequest<ResendVerificationResponse>('/api/auth/resend-verification', {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ email }),
    });
  },

  login(email: string, password: string): Promise<LoginResponse> {
    return apiRequest<LoginResponse>('/api/auth/login', {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ email, password }),
    });
  },

  selectShop(preAuthToken: string, shopId: number): Promise<SelectShopResponse> {
    return apiRequest<SelectShopResponse>('/api/auth/select-shop', {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ pre_auth_token: preAuthToken, shop_id: shopId }),
    });
  },

  async createSession(handoffToken: string): Promise<SessionResponse> {
    const session = await apiRequest<SessionResponse>('/api/auth/session', {
      method: 'POST',
      auth: false,
      body: JSON.stringify({ handoff_token: handoffToken }),
    });
    setAuthTokens(session.access_token, session.csrf_token);
    return session;
  },

  refreshSession(): Promise<SessionResponse | null> {
    return refreshAccessSession();
  },

  getMe(): Promise<MeResponse> {
    return apiRequest<MeResponse>('/api/auth/me', {
      method: 'GET',
      auth: true,
    });
  },

  async logout(): Promise<{ status: string }> {
    const res = await apiRequest<{ status: string }>('/api/auth/logout', {
      method: 'POST',
      auth: false,
      csrf: true,
    });
    clearAuthTokens();
    return res;
  },

  async logoutAll(): Promise<{ status: string }> {
    const res = await apiRequest<{ status: string }>('/api/auth/logout-all', {
      method: 'POST',
      auth: false,
      csrf: true,
    });
    clearAuthTokens();
    return res;
  },
};
