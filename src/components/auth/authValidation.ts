import { ApiError } from '../../services/apiClient';

const EMAIL_RE = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function validateEmail(raw: string): string | null {
  const clean = raw.trim().toLowerCase();
  if (!clean) return 'Email address is required.';
  if (clean.length < 5 || clean.length > 150 || !EMAIL_RE.test(clean)) {
    return 'Enter a valid email address.';
  }
  return null;
}

export function validateLoginForm(email: string, password: string): string | null {
  const emailErr = validateEmail(email);
  if (emailErr) return emailErr;
  if (!password) return 'Password is required.';
  return null;
}

export function getPasswordChecks(password: string) {
  return {
    minLength: password.length >= 10,
    maxLength: password.length <= 128,
    hasLetter: /\p{L}/u.test(password),
    hasDigitOrSymbol: /[\p{N}\p{P}\p{S}]/u.test(password) || /[^a-zA-Z0-9\s]/.test(password),
  };
}

export function validateRegisterForm(input: {
  shopName: string;
  fullName: string;
  email: string;
  password: string;
  confirmPassword: string;
}): string | null {
  const cleanShop = input.shopName.trim();
  const cleanName = input.fullName.trim();
  if (cleanShop.length < 2 || cleanShop.length > 150) {
    return 'Shop name must be between 2 and 150 characters.';
  }
  if (cleanName.length < 2 || cleanName.length > 120) {
    return 'Full name must be between 2 and 120 characters.';
  }
  const emailErr = validateEmail(input.email);
  if (emailErr) return emailErr;

  if (!input.password || !input.password.trim()) {
    return 'Password is required.';
  }
  const checks = getPasswordChecks(input.password);
  if (!checks.minLength) {
    return 'Password must be at least 10 characters long.';
  }
  if (!checks.maxLength) {
    return 'Password must not exceed 128 characters.';
  }
  if (!checks.hasLetter || !checks.hasDigitOrSymbol) {
    return 'Password must include at least one letter and one number or symbol.';
  }
  if (input.password !== input.confirmPassword) {
    return 'Passwords do not match.';
  }
  return null;
}

export function extractVerifyTokenFromSearch(search: string): string {
  if (!search) return '';
  const params = new URLSearchParams(search);
  return (params.get('token') ?? '').trim();
}

export function extractInviteTokenFromSearch(search: string): string {
  if (!search) return '';
  const params = new URLSearchParams(search);
  return (params.get('invite_token') ?? '').trim();
}

export function formatAuthError(err: unknown, fallback: string): string {
  if (err instanceof ApiError) {
    return err.message || fallback;
  }
  if (err instanceof TypeError) {
    return 'Unable to reach the server. Please check your connection and try again.';
  }
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return fallback;
}
