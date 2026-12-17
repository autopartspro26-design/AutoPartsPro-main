import { useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { Badge, primary, secondary } from '../UI';
import { AuthLayout } from './AuthLayout';
import { formatAuthError } from './authValidation';

export function ShopSelectScreen({ onCancel }: { onCancel: () => void }) {
  const { preAuthToken, availableShops, selectShop, createSession } = useAuth();
  const [selectedShopId, setSelectedShopId] = useState<number | null>(
    availableShops[0]?.id ?? null
  );
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleContinue() {
    if (submitting) return;
    if (!preAuthToken) {
      setError('Your login session expired. Please sign in again.');
      return;
    }
    const chosen = availableShops.find(s => s.id === selectedShopId);
    if (!chosen) {
      setError('Please select a valid shop to continue.');
      return;
    }

    setError(null);
    setSubmitting(true);
    try {
      const handoff = await selectShop(preAuthToken, chosen.id);
      await createSession(handoff.handoff_token);
    } catch (err) {
      setError(formatAuthError(err, 'Unable to open shop session. Please sign in again.'));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthLayout
      title="Select a shop"
      subtitle="Choose which workshop you want to access"
    >
      {error && (
        <div
          role="alert"
          className="mb-4 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs font-medium text-red-700"
        >
          {error}
        </div>
      )}

      <div className="space-y-2.5" role="radiogroup" aria-label="Available shops">
        {availableShops.map(shop => {
          const active = selectedShopId === shop.id;
          return (
            <button
              key={shop.id}
              type="button"
              role="radio"
              aria-checked={active}
              disabled={submitting}
              onClick={() => setSelectedShopId(shop.id)}
              className={`flex w-full items-center justify-between gap-3 rounded-xl border px-4 py-3 text-left transition cursor-pointer ${
                active
                  ? 'border-blue-600 bg-blue-50/60 ring-2 ring-blue-500/15'
                  : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/70'
              }`}
            >
              <div className="min-w-0">
                <p className="truncate text-sm font-semibold text-slate-900">{shop.name}</p>
              </div>
              <Badge tone={active ? 'blue' : 'slate'}>{shop.role}</Badge>
            </button>
          );
        })}
      </div>

      <div className="mt-5 flex flex-col gap-2.5">
        <button
          type="button"
          disabled={submitting || selectedShopId === null}
          onClick={() => void handleContinue()}
          className={`${primary} w-full`}
        >
          {submitting ? 'Opening workspace...' : 'Continue to workspace'}
        </button>
        <button
          type="button"
          disabled={submitting}
          onClick={onCancel}
          className={`${secondary} w-full`}
        >
          Back to sign in
        </button>
      </div>
    </AuthLayout>
  );
}
