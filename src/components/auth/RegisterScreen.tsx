import { useState, type FormEvent } from 'react';
import { useAuth } from '../../context/AuthContext';
import { input, primary } from '../UI';
import { AuthLayout } from './AuthLayout';
import { formatAuthError, getPasswordChecks, validateRegisterForm } from './authValidation';

export function RegisterScreen({
  onGoLogin,
  onPendingVerification,
}: {
  onGoLogin: () => void;
  onPendingVerification: (email: string, message: string) => void;
}) {
  const { register } = useAuth();
  const [shopName, setShopName] = useState('');
  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const checks = getPasswordChecks(password);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (submitting) return;

    const validationError = validateRegisterForm({
      shopName,
      fullName,
      email,
      password,
      confirmPassword,
    });
    if (validationError) {
      setError(validationError);
      return;
    }

    setError(null);
    setSubmitting(true);
    try {
      const res = await register({
        shop_name: shopName.trim(),
        full_name: fullName.trim(),
        email: email.trim(),
        password,
      });
      onPendingVerification(email.trim(), res.message);
    } catch (err) {
      setError(formatAuthError(err, 'Registration failed. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthLayout title="Create shop account" subtitle="Register your workshop on AutoParts Pro">
      {error && (
        <div
          role="alert"
          className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700"
        >
          {error}
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-3.5" noValidate>
        <div>
          <label htmlFor="reg-shop-name" className="mb-1 block text-xs font-semibold text-slate-700">
            Shop name
          </label>
          <input
            id="reg-shop-name"
            type="text"
            required
            disabled={submitting}
            className={input}
            placeholder="Apex Auto Spares"
            value={shopName}
            onChange={e => setShopName(e.target.value)}
          />
        </div>

        <div>
          <label htmlFor="reg-full-name" className="mb-1 block text-xs font-semibold text-slate-700">
            Full name
          </label>
          <input
            id="reg-full-name"
            type="text"
            autoComplete="name"
            required
            disabled={submitting}
            className={input}
            placeholder="Rajesh Sharma"
            value={fullName}
            onChange={e => setFullName(e.target.value)}
          />
        </div>

        <div>
          <label htmlFor="reg-email" className="mb-1 block text-xs font-semibold text-slate-700">
            Email address
          </label>
          <input
            id="reg-email"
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
          <label htmlFor="reg-password" className="mb-1 block text-xs font-semibold text-slate-700">
            Password
          </label>
          <div className="relative">
            <input
              id="reg-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              required
              disabled={submitting}
              className={`${input} pr-16`}
              placeholder="At least 10 characters"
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
          <ul className="mt-1.5 space-y-0.5 text-[11px] text-slate-500">
            <li className={checks.minLength ? 'text-emerald-700 font-medium' : ''}>
              • At least 10 characters
            </li>
            <li className={checks.hasLetter && checks.hasDigitOrSymbol ? 'text-emerald-700 font-medium' : ''}>
              • Includes at least one letter and one number or symbol
            </li>
          </ul>
        </div>

        <div>
          <label htmlFor="reg-confirm-password" className="mb-1 block text-xs font-semibold text-slate-700">
            Confirm password
          </label>
          <input
            id="reg-confirm-password"
            type={showPassword ? 'text' : 'password'}
            autoComplete="new-password"
            required
            disabled={submitting}
            className={input}
            placeholder="Re-enter password"
            value={confirmPassword}
            onChange={e => setConfirmPassword(e.target.value)}
          />
        </div>

        <button type="submit" disabled={submitting} className={`${primary} w-full mt-1`}>
          {submitting ? 'Creating account...' : 'Create account'}
        </button>
      </form>

      <div className="mt-5 border-t border-slate-100 pt-4 text-xs text-slate-600">
        Already have an account?{' '}
        <button
          type="button"
          onClick={onGoLogin}
          className="font-semibold text-blue-600 hover:text-blue-700 cursor-pointer"
        >
          Back to sign in
        </button>
      </div>
    </AuthLayout>
  );
}
