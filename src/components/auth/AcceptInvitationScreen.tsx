import React, { useState } from 'react';
import { staffApi } from '../../services/businessApi';
import { AuthLayout } from './AuthLayout';
import { formatAuthError, getPasswordChecks, validateEmail } from './authValidation';

interface AcceptInvitationScreenProps {
  initialToken: string;
  onAccepted: (message: string, requiresVerification: boolean, email: string) => void;
  onGoLogin: () => void;
}

export function AcceptInvitationScreen({
  initialToken,
  onAccepted,
  onGoLogin,
}: AcceptInvitationScreenProps) {
  const [token, setToken] = useState(initialToken);
  const [email, setEmail] = useState('');
  const [fullName, setFullName] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const pwChecks = getPasswordChecks(password);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (submitting) return;
    setError(null);

    const cleanToken = token.trim();
    if (!cleanToken) {
      setError('Invitation token is required.');
      return;
    }

    const emailErr = validateEmail(email);
    if (emailErr) {
      setError(emailErr);
      return;
    }

    const cleanName = fullName.trim();
    if (cleanName && (cleanName.length < 2 || cleanName.length > 120)) {
      setError('Full name must be between 2 and 120 characters.');
      return;
    }

    if (password) {
      if (!pwChecks.minLength) {
        setError('Password must be at least 10 characters long.');
        return;
      }
      if (!pwChecks.maxLength) {
        setError('Password must not exceed 128 characters.');
        return;
      }
      if (!pwChecks.hasLetter || !pwChecks.hasDigitOrSymbol) {
        setError('Password must include at least one letter and one number or symbol.');
        return;
      }
      if (password !== confirmPassword) {
        setError('Passwords do not match.');
        return;
      }
    }

    setSubmitting(true);
    try {
      const res = await staffApi.acceptInvitation({
        token: cleanToken,
        email: email.trim().toLowerCase(),
        ...(cleanName ? { full_name: cleanName } : {}),
        ...(password ? { password } : {}),
      });
      onAccepted(
        res.message || 'Invitation accepted.',
        Boolean(res.requires_email_verification),
        email.trim().toLowerCase()
      );
    } catch (err) {
      setError(formatAuthError(err, 'Unable to accept invitation. Please check your details and try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthLayout
      title="Accept Team Invitation"
      subtitle="Join your shop workspace on AutoParts Pro"
    >
      <form className="space-y-4" onSubmit={handleSubmit} noValidate>
        {error && (
          <div
            role="alert"
            className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700"
          >
            {error}
          </div>
        )}

        <div>
          <label htmlFor="invite-token" className="mb-1 block text-xs font-medium text-slate-700">
            Invitation Token
          </label>
          <input
            id="invite-token"
            type="text"
            value={token}
            onChange={e => setToken(e.target.value)}
            required
            placeholder="Paste invitation token"
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20"
          />
        </div>

        <div>
          <label htmlFor="invite-email" className="mb-1 block text-xs font-medium text-slate-700">
            Invited Email Address
          </label>
          <input
            id="invite-email"
            type="email"
            autoComplete="email"
            value={email}
            onChange={e => setEmail(e.target.value)}
            required
            placeholder="name@company.com"
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20"
          />
        </div>

        <div>
          <label htmlFor="invite-fullname" className="mb-1 block text-xs font-medium text-slate-700">
            Full Name <span className="font-normal text-slate-400">(required for new accounts)</span>
          </label>
          <input
            id="invite-fullname"
            type="text"
            autoComplete="name"
            value={fullName}
            onChange={e => setFullName(e.target.value)}
            placeholder="e.g. Ramesh Kumar"
            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20"
          />
        </div>

        <div>
          <label htmlFor="invite-password" className="mb-1 block text-xs font-medium text-slate-700">
            Password <span className="font-normal text-slate-400">(required for new accounts)</span>
          </label>
          <div className="relative">
            <input
              id="invite-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              value={password}
              onChange={e => setPassword(e.target.value)}
              placeholder="Minimum 10 characters"
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 pr-14 text-sm text-slate-900 outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20"
            />
            <button
              type="button"
              onClick={() => setShowPassword(v => !v)}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs font-medium text-slate-500 hover:text-slate-800"
            >
              {showPassword ? 'Hide' : 'Show'}
            </button>
          </div>
        </div>

        {password.length > 0 && (
          <div>
            <label htmlFor="invite-confirm-password" className="mb-1 block text-xs font-medium text-slate-700">
              Confirm Password
            </label>
            <input
              id="invite-confirm-password"
              type={showPassword ? 'text' : 'password'}
              autoComplete="new-password"
              value={confirmPassword}
              onChange={e => setConfirmPassword(e.target.value)}
              placeholder="Re-enter password"
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 outline-none focus:border-blue-600 focus:ring-2 focus:ring-blue-600/20"
            />
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          className="w-full rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-blue-700 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {submitting ? 'Accepting Invitation...' : 'Accept Invitation'}
        </button>

        <div className="border-t border-slate-100 pt-3 text-center text-xs text-slate-600">
          Already have an active account?{' '}
          <button
            type="button"
            onClick={onGoLogin}
            className="font-semibold text-blue-600 hover:text-blue-700"
          >
            Back to Sign In
          </button>
        </div>
      </form>
    </AuthLayout>
  );
}
