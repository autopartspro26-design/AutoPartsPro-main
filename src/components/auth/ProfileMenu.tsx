import { useEffect, useRef, useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { formatBackendRoleLabel } from '../../types/auth';
import { Badge, danger, Icon, Modal, secondary } from '../UI';
import { formatAuthError } from './authValidation';

export function ProfileMenu() {
  const { user, shop, role, logout, logoutAll } = useAuth();
  const [open, setOpen] = useState(false);
  const [showLogoutAllModal, setShowLogoutAllModal] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [loggingOutAll, setLoggingOutAll] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);

  const displayName = user?.full_name || 'Authenticated User';
  const email = user?.email || '';
  const shopName = shop?.name || '';
  const roleLabel = role ? formatBackendRoleLabel(role) : '';
  const initials = displayName
    .split(' ')
    .filter(Boolean)
    .map(n => n[0])
    .join('')
    .slice(0, 2)
    .toUpperCase() || 'AU';

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  async function handleLogout() {
    if (loggingOut || loggingOutAll) return;
    setError(null);
    setLoggingOut(true);
    try {
      await logout();
    } catch (err) {
      setError(formatAuthError(err, 'Logout failed. Please try again.'));
    } finally {
      setLoggingOut(false);
    }
  }

  async function handleLogoutAll() {
    if (loggingOut || loggingOutAll) return;
    setError(null);
    setLoggingOutAll(true);
    try {
      await logoutAll();
    } catch (err) {
      setError(formatAuthError(err, 'Unable to revoke all sessions. Please try again.'));
    } finally {
      setLoggingOutAll(false);
    }
  }

  return (
    <div ref={menuRef} className="relative">
      <button
        type="button"
        aria-label="Account menu"
        aria-haspopup="menu"
        aria-expanded={open}
        onClick={() => {
          setError(null);
          setOpen(v => !v);
        }}
        className="flex items-center gap-2 rounded-xl px-1.5 py-1 text-left transition hover:bg-slate-100/80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 cursor-pointer"
      >
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-blue-50 text-xs font-bold text-blue-700 ring-1 ring-blue-100">
          {initials}
        </span>
        <div className="hidden sm:block text-left min-w-0">
          <p className="max-w-[140px] truncate text-xs font-semibold text-slate-900 leading-tight">
            {displayName}
          </p>
          <p className="max-w-[140px] truncate text-[11px] font-medium text-slate-500 leading-tight">
            {roleLabel}
          </p>
        </div>
        <Icon name="down" className="h-3.5 w-3.5 text-slate-400" />
      </button>

      {open && (
        <div
          role="menu"
          aria-label="Account details and session actions"
          className="absolute right-0 z-50 mt-2 w-72 max-w-[calc(100vw-2rem)] rounded-2xl border border-slate-200/90 bg-white p-4 shadow-lg"
        >
          <div className="border-b border-slate-100 pb-3">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate text-sm font-bold text-slate-900">{displayName}</p>
                <p className="truncate text-xs text-slate-500">{email}</p>
              </div>
              {roleLabel && <Badge tone="blue">{roleLabel}</Badge>}
            </div>
            {shopName && (
              <p className="mt-2 truncate text-xs text-slate-600">
                Shop: <span className="font-semibold text-slate-800">{shopName}</span>
              </p>
            )}
          </div>

          {error && (
            <div
              role="alert"
              className="mt-3 rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700"
            >
              {error}
            </div>
          )}

          <div className="mt-3 flex flex-col gap-2">
            <button
              type="button"
              role="menuitem"
              disabled={loggingOut || loggingOutAll}
              onClick={() => void handleLogout()}
              className={`${secondary} w-full justify-start text-xs`}
            >
              {loggingOut ? 'Logging out...' : 'Log out'}
            </button>
            <button
              type="button"
              role="menuitem"
              disabled={loggingOut || loggingOutAll}
              onClick={() => {
                setError(null);
                setOpen(false);
                setShowLogoutAllModal(true);
              }}
              className="inline-flex min-h-9 w-full items-center justify-start rounded-xl border border-red-200/80 bg-red-50/60 px-3.5 text-xs font-semibold text-red-700 transition hover:bg-red-100/80 disabled:opacity-50 cursor-pointer"
            >
              Log out from all devices
            </button>
          </div>
        </div>
      )}

      {showLogoutAllModal && (
        <Modal
          title="Log out from all devices"
          close={() => {
            if (!loggingOutAll) {
              setError(null);
              setShowLogoutAllModal(false);
            }
          }}
        >
          <div className="space-y-4">
            <p className="text-sm text-slate-600">
              This will revoke your current session and all other active sessions across every device and browser. You will need to sign in again.
            </p>

            {error && (
              <div
                role="alert"
                className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700"
              >
                {error}
              </div>
            )}

            <div className="flex flex-col-reverse gap-2 sm:flex-row sm:justify-end">
              <button
                type="button"
                disabled={loggingOutAll}
                onClick={() => {
                  setError(null);
                  setShowLogoutAllModal(false);
                }}
                className={secondary}
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={loggingOutAll}
                onClick={() => void handleLogoutAll()}
                className={danger}
              >
                {loggingOutAll ? 'Revoking sessions...' : 'Confirm log out all'}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}
