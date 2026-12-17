import { useState, type FormEvent } from 'react';
import { useAuth } from '../../context/AuthContext';
import { input, primary } from '../UI';
import { AuthLayout } from './AuthLayout';
import { formatAuthError, validateLoginForm } from './authValidation';

export function LoginScreen({
  onGoRegister,
  onGoVerify,
  initialNotice,
}: {
  onGoRegister: () => void;
  onGoVerify: (email?: string) => void;
  initialNotice?: string | null;
}) {
  const { login, selectShop, createSession } = useAuth();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (submitting) return;

    const validationError = validateLoginForm(email, password);
    if (validationError) {
      setError(validationError);
      return;
    }

    setError(null);
    setSubmitting(true);
    try {
      const res = await login(email.trim(), password);
      if (res.shops.length === 1) {
        const handoff = await selectShop(res.pre_auth_token, res.shops[0].id);
        await createSession(handoff.handoff_token);
      }
      // If res.shops.length > 1, AuthContext status becomes 'pre_auth' and AuthGate renders ShopSelectScreen.
    } catch (err) {
      setError(formatAuthError(err, 'Sign in failed. Please check your credentials and try again.'));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthLayout title="Sign in" subtitle="Access your AutoParts Pro workspace">
      {initialNotice && (
        <div
          role="status"
          className="mb-4 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs font-medium text-emerald-800"
        >
          {initialNotice}
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700"
        >
          {error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-4" noValidate>
        <div>
          <label htmlFor="login-email" className="mb-1.5 block text-xs font-semibold text-slate-700">
            Email address
          </label>
          <input
            id="login-email"
            type="email"
            autoComplete="email"
            required
            disabled={submitting}
            className={input}
            placeholder="owner@workshop.com"
            value={email}
            onChange={e => setEmail(e.target.value)}
          />
        </div>

        <div>
          <label htmlFor="login-password" className="mb-1.5 block text-xs font-semibold text-slate-700">
            Password
          </label>
          <div className="relative">
            <input
              id="login-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="current-password"
              required
              disabled={submitting}
              className={`${input} pr-16`}
              placeholder="Enter your password"
              value={password}
              onChange={e => setPassword(e.target.value)}
            />
            <button
              type="button"
              onClick={() => setShowPassword(v => !v)}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md px-2 py-1 text-xs font-semibold text-slate-500 hover:text-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 cursor-pointer"
              aria-label={showPassword ? 'Hide password' : 'Show password'}
            >
              {showPassword ? 'Hide' : 'Show'}
            </button>
          </div>
        </div>

        <button type="submit" disabled={submitting} className={`${primary} w-full`}>
          {submitting ? 'Signing in...' : 'Sign in'}
        </button>
      </form>

      <div className="mt-5 flex flex-col gap-2 border-t border-slate-100 pt-4 text-xs text-slate-600 sm:flex-row sm:items-center sm:justify-between">
        <button
          type="button"
          onClick={onGoRegister}
          className="font-semibold text-blue-600 hover:text-blue-700 text-left cursor-pointer"
        >
          Create a new shop account
        </button>
        <button
          type="button"
          onClick={() => onGoVerify(email.trim() || undefined)}
          className="font-medium text-slate-500 hover:text-slate-800 text-left sm:text-right cursor-pointer"
        >
          Verify email / Resend link
        </button>
      </div>
    </AuthLayout>
  );
}
