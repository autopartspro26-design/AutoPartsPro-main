import type { Role } from './index';

export type BackendRole = 'Shop Owner' | 'Admin' | 'Billing Staff' | 'Viewer';

export type AuthStatus = 'loading' | 'unauthenticated' | 'pre_auth' | 'authenticated';

export interface AuthUser {
  id: number;
  full_name: string;
  email: string;
}

export interface AuthShop {
  id: number;
  name: string;
  role?: BackendRole;
}

export interface RegisterRequest {
  shop_name: string;
  full_name: string;
  email: string;
  password: string;
}

export interface RegisterResponse {
  status: 'pending_verification';
  message: string;
}

export interface VerifyEmailResponse {
  status: 'verified';
  message: string;
  pre_auth_token?: string;
  expires_in_seconds?: number;
  shops?: Array<{
    id: number;
    name: string;
    role: BackendRole;
  }>;
}

export interface ResendVerificationResponse {
  status: 'ok';
  message: string;
}

export interface LoginResponse {
  status: 'pre_auth_required';
  pre_auth_token: string;
  expires_in_seconds: number;
  shops: Array<{
    id: number;
    name: string;
    role: BackendRole;
  }>;
}

export interface SelectShopResponse {
  status: 'handoff_ready';
  handoff_token: string;
  expires_in_seconds: number;
  shop: {
    id: number;
    name: string;
    role: BackendRole;
  };
}

export interface SessionResponse {
  access_token: string;
  expires_in_seconds: number;
  csrf_token: string;
  user: AuthUser;
  shop: {
    id: number;
    name: string;
  };
  role: BackendRole;
}

export interface MeResponse {
  user: AuthUser;
  shop: {
    id: number;
    name: string;
  };
  role: BackendRole;
}

export function mapBackendRoleToFrontendRole(role: BackendRole): Role {
  if (role === 'Shop Owner' || role === 'Admin') {
    return 'Admin / Owner';
  }
  if (role === 'Billing Staff') {
    return 'Billing Staff';
  }
  return 'Viewer';
}

export function formatBackendRoleLabel(role: BackendRole): string {
  if (role === 'Shop Owner') return 'Admin / Owner';
  if (role === 'Admin') return 'Admin';
  if (role === 'Billing Staff') return 'Billing Staff';
  return 'Viewer';
}
