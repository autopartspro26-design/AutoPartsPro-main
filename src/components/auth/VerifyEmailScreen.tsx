import { useEffect, useRef, useState, type ClipboardEvent, type FormEvent, type KeyboardEvent } from 'react';
import { useAuth } from '../../context/AuthContext';
import { input, primary, secondary } from '../UI';
import { AuthLayout } from './AuthLayout';
import { formatAuthError, validateEmail } from './authValidation';

const OTP_LENGTH = 6;

export function VerifyEmailScreen({
  initialEmail,
  initialMessage,
  onVerified,
  onGoLogin,
}: {
  initialEmail?: string;
  initialMessage?: string | null;
  onVerified: (message: string) => void;
  onGoLogin: () => void;
}) {
  const { verifyEmail, resendVerification } = useAuth();
  const [email, setEmail] = useState((initialEmail ?? '').trim());
  const [digits, setDigits] = useState<string[]>(Array(OTP_LENGTH).fill(''));
  const [verifying, setVerifying] = useState(false);
  const [verifiedMessage, setVerifiedMessage] = useState<string | null>(null);
  const [verifyError, setVerifyError] = useState<string | null>(null);

  const [resending, setResending] = useState(false);
  const [resendStatus, setResendStatus] = useState<string | null>(initialMessage ?? null);
  const [resendError, setResendError] = useState<string | null>(null);
  const [cooldownSeconds, setCooldownSeconds] = useState<number>(initialMessage ? 60 : 0);

  const inputRefs = useRef<Array<HTMLInputElement | null>>([]);
  const hasLockedEmail = Boolean((initialEmail ?? '').trim());

  useEffect(() => {
    if (cooldownSeconds <= 0) return;
    const timer = window.setInterval(() => {
      setCooldownSeconds(prev => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSeconds]);

  useEffect(() => {
    inputRefs.current[0]?.focus();
  }, []);

  const otpValue = digits.join('');

  async function submitOtp(code: string) {
    const emailErr = validateEmail(email);
    if (emailErr) {
      setVerifyError(emailErr);
      return;
    }
    if (!/^\d{6}$/.test(code)) {
      setVerifyError('Enter the 6-digit verification code sent to your email.');
      return;
    }

    setVerifyError(null);
    setVerifying(true);
    try {
      const res = await verifyEmail(email.trim().toLowerCase(), code);
      if (!res.pre_auth_token) {
        setVerifiedMessage(res.message);
      }
    } catch (err) {
      setVerifyError(formatAuthError(err, 'Invalid or expired verification code.'));
    } finally {
      setVerifying(false);
    }
  }

  function handleDigitChange(index: number, raw: string) {
    const onlyDigits = raw.replace(/\D/g, '');
    if (!onlyDigits) {
      setDigits(prev => {
        const next = [...prev];
        next[index] = '';
        return next;
      });
      return;
    }

    if (onlyDigits.length > 1) {
      const chars = onlyDigits.slice(0, OTP_LENGTH).split('');
      setDigits(prev => {
        const next = [...prev];
        for (let i = 0; i < chars.length && index + i < OTP_LENGTH; i += 1) {
          next[index + i] = chars[i];
        }
        return next;
      });
      const targetIdx = Math.min(index + chars.length, OTP_LENGTH - 1);
      inputRefs.current[targetIdx]?.focus();
      return;
    }

    setDigits(prev => {
      const next = [...prev];
      next[index] = onlyDigits;
      return next;
    });
    if (index < OTP_LENGTH - 1) {
      inputRefs.current[index + 1]?.focus();
    }
  }

  function handleKeyDown(index: number, e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'Backspace') {
      if (digits[index]) {
        e.preventDefault();
        setDigits(prev => {
          const next = [...prev];
          next[index] = '';
          return next;
        });
      } else if (index > 0) {
        e.preventDefault();
        setDigits(prev => {
          const next = [...prev];
          next[index - 1] = '';
          return next;
        });
        inputRefs.current[index - 1]?.focus();
      }
    } else if (e.key === 'ArrowLeft' && index > 0) {
      e.preventDefault();
      inputRefs.current[index - 1]?.focus();
    } else if (e.key === 'ArrowRight' && index < OTP_LENGTH - 1) {
      e.preventDefault();
      inputRefs.current[index + 1]?.focus();
    }
  }

  function handlePaste(e: ClipboardEvent<HTMLInputElement>) {
    const pasted = e.clipboardData.getData('text').replace(/\D/g, '').slice(0, OTP_LENGTH);
    if (!pasted) return;
    e.preventDefault();
    const next = Array(OTP_LENGTH).fill('');
    for (let i = 0; i < pasted.length; i += 1) {
      next[i] = pasted[i];
    }
    setDigits(next);
    const focusIdx = Math.min(pasted.length, OTP_LENGTH - 1);
    inputRefs.current[focusIdx]?.focus();
  }

  async function handleVerifySubmit(e: FormEvent) {
    e.preventDefault();
    if (verifying) return;
    await submitOtp(otpValue);
  }

  async function handleResend() {
    if (resending || cooldownSeconds > 0) return;
    const emailErr = validateEmail(email);
    if (emailErr) {
      setResendError(emailErr);
      return;
    }

    setResendError(null);
    setResendStatus(null);
    setResending(true);
    try {
      const res = await resendVerification(email.trim().toLowerCase());
      setResendStatus(res.message);
      setDigits(Array(OTP_LENGTH).fill(''));
      setVerifyError(null);
      setCooldownSeconds(60);
      inputRefs.current[0]?.focus();
    } catch (err) {
      setResendError(formatAuthError(err, 'Unable to resend verification code.'));
    } finally {
      setResending(false);
    }
  }

  return (
    <AuthLayout
      title="Verify your email"
      subtitle="Enter the 6-digit verification code sent to your email"
    >
      {resendStatus && (
        <div
          role="status"
          className="mb-4 rounded-xl border border-blue-200 bg-blue-50 px-3.5 py-2.5 text-xs font-medium text-blue-800"
        >
          {resendStatus}
        </div>
      )}

      {verifiedMessage && (
        <div
          role="status"
          className="mb-4 space-y-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-3 text-xs font-medium text-emerald-800"
        >
          <p>{verifiedMessage}</p>
          <button
            type="button"
            className={`${primary} w-full`}
            onClick={() => onVerified(verifiedMessage)}
          >
            Continue to sign in
          </button>
        </div>
      )}

      {verifyError && (
        <div
          role="alert"
          className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700"
        >
          {verifyError}
        </div>
      )}

      {!verifiedMessage && (
        <form onSubmit={handleVerifySubmit} className="space-y-4" noValidate>
          {hasLockedEmail ? (
            <div className="rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-600">
              Verification code sent to{' '}
              <span className="font-semibold text-slate-900">{email}</span>
            </div>
          ) : (
            <div>
              <label htmlFor="verify-otp-email" className="mb-1 block text-xs font-semibold text-slate-700">
                Registered email address
              </label>
              <input
                id="verify-otp-email"
                type="email"
                autoComplete="email"
                disabled={verifying || resending}
                className={input}
                placeholder="owner@workshop.com"
                value={email}
                onChange={e => setEmail(e.target.value)}
              />
            </div>
          )}

          <div>
            <span className="mb-1.5 block text-xs font-semibold text-slate-700">
              6-digit verification code
            </span>
            <div className="grid grid-cols-6 gap-2" role="group" aria-label="6-digit verification code">
              {digits.map((digit, idx) => (
                <input
                  key={idx}
                  ref={el => {
                    inputRefs.current[idx] = el;
                  }}
                  type="text"
                  inputMode="numeric"
                  autoComplete={idx === 0 ? 'one-time-code' : 'off'}
                  maxLength={1}
                  aria-label={`Verification code digit ${idx + 1}`}
                  disabled={verifying}
                  value={digit}
                  onChange={e => handleDigitChange(idx, e.target.value)}
                  onKeyDown={e => handleKeyDown(idx, e)}
                  onPaste={handlePaste}
                  className="h-12 w-full rounded-xl border border-slate-200/90 bg-white text-center font-mono text-lg font-bold text-slate-900 shadow-xs transition outline-none focus:border-blue-500 focus:ring-3 focus:ring-blue-500/15 disabled:bg-slate-50 disabled:text-slate-400"
                />
              ))}
            </div>
            <p className="mt-1.5 text-[11px] text-slate-500">
              Code expires in 5 minutes. You can paste all 6 digits at once.
            </p>
          </div>

          <button
            type="submit"
            disabled={verifying || otpValue.length !== OTP_LENGTH}
            className={`${primary} w-full`}
          >
            {verifying ? 'Verifying & signing in...' : 'Verify & Continue'}
          </button>
        </form>
      )}

      <div className="mt-5 border-t border-slate-100 pt-4">
        {resendError && (
          <div
            role="alert"
            className="mb-3 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2 text-xs font-medium text-red-700"
          >
            {resendError}
          </div>
        )}

        <button
          type="button"
          disabled={resending || cooldownSeconds > 0}
          onClick={() => void handleResend()}
          className={`${secondary} w-full`}
        >
          {resending
            ? 'Sending new OTP...'
            : cooldownSeconds > 0
              ? `Resend OTP (${cooldownSeconds}s)`
              : 'Resend OTP'}
        </button>

        <p className="mt-4 text-center text-xs text-slate-500">
          <button
            type="button"
            onClick={onGoLogin}
            className="font-semibold text-blue-600 hover:text-blue-700 cursor-pointer"
          >
            Back to sign in
          </button>
        </p>
      </div>
    </AuthLayout>
  );
}
