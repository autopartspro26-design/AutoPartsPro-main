import { useEffect, useRef, type ReactNode } from 'react';

const paths: Record<string, ReactNode> = {
  grid: <><rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/></>,
  bag: <><path d="M5 7h14l2 14H3L5 7Z"/><path d="M8 8V6a4 4 0 0 1 8 0v2"/></>,
  scan: <><path d="M8 3H3v5m13-5h5v5M3 16v5h5m8 0h5v-5M7 7v10m4-10v10m3-10v10m3-10v10"/></>,
  box: <><path d="m12 2 9 5v10l-9 5-9-5V7l9-5Zm0 10 9-5M3 7l9 5v10M7 4.8l10 5.5"/></>,
  layers: <><path d="m12 3 10 5-10 5L2 8l10-5Zm-10 9 10 5 10-5M2 16l10 5 10-5"/></>,
  car: <><path d="m5 7 2-4h10l2 4 2 3v8H3v-8l2-3Zm0 0h14M3 12h18M6 18v3m12-3v3M6 15h2m8 0h2"/></>,
  cart: <><path d="M2 3h3l3 13h11l3-10H6"/><circle cx="9" cy="21" r="1.5"/><circle cx="18" cy="21" r="1.5"/></>,
  users: <><circle cx="9" cy="7" r="4"/><path d="M2 21v-2a6 6 0 0 1 12 0v2m2-18a4 4 0 0 1 0 8m2 3a6 6 0 0 1 3 7"/></>,
  file: <><path d="M14 2H5a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V7l-5-5Zm0 0v6h5M8 12h8m-8 4h8"/></>,
  back: <><path d="m8 4-5 5 5 5M3 9h12a6 6 0 0 1 0 12h-3"/></>,
  chart: <><path d="M3 3v18h19M7 16v-5m5 5V6m5 10v-8"/></>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  settings: <><path d="m9 3-1 3-3 1-2 4 2 2v4l4 2 2 3 4-2 3-1 2-4-1-3 1-4-4-2-2-3Z"/><circle cx="12" cy="12" r="3"/></>,
  search: <><circle cx="10" cy="10" r="7"/><path d="m15 15 6 6"/></>,
  plus: <path d="M12 5v14M5 12h14"/>,
  chevron: <path d="m9 5 7 7-7 7"/>,
  down: <path d="m6 9 6 6 6-6"/>,
  arrow: <path d="m5 15 6-6 4 4 6-9m-6 0h6v6"/>,
  bell: <><path d="M5 16h14l-2-3V8A5 5 0 0 0 7 8v5l-2 3Zm5 4h4"/></>,
  download: <><path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 2v6m10-6v6M3 11h18"/></>,
  check: <path d="m5 12 4 4L20 5"/>,
  alert: <><path d="m12 3 10 18H2L12 3Zm0 6v5m0 3v1"/></>,
  close: <path d="m6 6 12 12M6 18 18 6"/>,
  help: <><circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 4 3v2m-1 3h.01"/></>,
  camera: <><path d="M3 7h4l2-3h6l2 3h4v14H3Z"/><circle cx="12" cy="13" r="4"/></>,
  rupee: <path d="M6 4h13M6 8h13M9 4a5 5 0 0 1 0 10H6l10 7"/>,
  wrench: <><path d="M21 3a6 6 0 0 1-7 8L5 21l-3-3 10-9a6 6 0 0 1 8-7l-4 4 2 2 3-5Z"/></>,
  tag: <><path d="M12 2H2v10l9.29 9.29a2 2 0 0 0 2.83 0l6.59-6.59a2 2 0 0 0 0-2.83L12 2Z"/><circle cx="7" cy="7" r="1.5"/></>,
  printer: <><path d="M6 9V2h12v7M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/></>,
};

export function Icon({ name, className = '' }: { name: string; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`h-5 w-5 shrink-0 ${className}`}
      aria-hidden="true"
    >
      {paths[name] || paths.box}
    </svg>
  );
}

export const button =
  'inline-flex min-h-10 items-center justify-center gap-2 rounded-xl px-4 text-sm font-semibold transition-all duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2 active:scale-[0.98] disabled:cursor-not-allowed disabled:opacity-50 disabled:active:scale-100 cursor-pointer select-none';

export const primary = `${button} bg-gradient-to-r from-blue-600 to-indigo-600 text-white shadow-sm shadow-blue-500/25 hover:from-blue-700 hover:to-indigo-700 hover:shadow`;

export const secondary = `${button} border border-slate-200 bg-white text-slate-700 shadow-xs hover:bg-slate-50 hover:text-slate-900 hover:border-slate-300`;

export const danger = `${button} bg-red-600 text-white hover:bg-red-700 shadow-sm shadow-red-500/20`;

export const input =
  'min-h-10 w-full rounded-xl border border-slate-200/90 bg-white px-3.5 py-2 text-sm text-slate-800 placeholder-slate-400 shadow-xs transition duration-150 outline-none focus:border-blue-500 focus:ring-3 focus:ring-blue-500/15 disabled:bg-slate-50 disabled:text-slate-400';

export function Badge({ children, tone = 'green' }: { children: ReactNode; tone?: string }) {
  const tones: Record<string, string> = {
    red: 'bg-red-50 text-red-700 border-red-200/60 ring-red-600/10',
    amber: 'bg-amber-50 text-amber-700 border-amber-200/60 ring-amber-600/10',
    blue: 'bg-blue-50 text-blue-700 border-blue-200/60 ring-blue-600/10',
    purple: 'bg-purple-50 text-purple-700 border-purple-200/60 ring-purple-600/10',
    green: 'bg-emerald-50 text-emerald-700 border-emerald-200/60 ring-emerald-600/10',
    slate: 'bg-slate-100 text-slate-700 border-slate-200 ring-slate-600/10',
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold ring-1 ring-inset ${
        tones[tone] || tones.green
      }`}
    >
      {children}
    </span>
  );
}

export function Panel({
  title,
  subtitle,
  action,
  children,
  className = '',
}: {
  title?: string;
  subtitle?: string;
  action?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`min-w-0 rounded-2xl border border-slate-200/80 bg-white shadow-xs transition-shadow hover:shadow-sm ${className}`}>
      {title && (
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100/90 px-6 py-4.5">
          <div>
            <h2 className="text-[15px] font-bold tracking-tight text-slate-900">{title}</h2>
            {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
          </div>
          {action}
        </div>
      )}
      {children}
    </section>
  );
}

export function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const closeRef = useRef(close);
  closeRef.current = close;

  useEffect(() => {
    const old = document.activeElement as HTMLElement;
    const el = ref.current!;
    const focusable = () =>
      Array.from(el.querySelectorAll<HTMLElement>('input,select,textarea,button,[tabindex="0"]')).filter(
        x => !x.hasAttribute('disabled')
      );
    focusable()[0]?.focus();
    const key = (e: KeyboardEvent) => {
      if (e.key === 'Escape') closeRef.current();
      if (e.key === 'Tab') {
        const all = focusable();
        const first = all[0],
          last = all[all.length - 1];
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault();
          last?.focus();
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault();
          first?.focus();
        }
      }
    };
    document.addEventListener('keydown', key);
    return () => {
      document.removeEventListener('keydown', key);
      old?.focus();
    };
  }, []);

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs transition-opacity"
      onMouseDown={e => e.target === e.currentTarget && close()}
    >
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby="dialog-title"
        className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-3xl bg-white shadow-2xl ring-1 ring-slate-900/10"
      >
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-slate-100 bg-white/95 px-6 py-4 backdrop-blur-sm">
          <h2 id="dialog-title" className="text-lg font-bold text-slate-900">
            {title}
          </h2>
          <button
            aria-label="Close dialog"
            className="flex h-9 w-9 items-center justify-center rounded-xl text-slate-400 hover:bg-slate-100 hover:text-slate-700 transition"
            onClick={close}
          >
            <Icon name="close" className="h-5 w-5" />
          </button>
        </div>
        <div className="p-6 md:p-7">{children}</div>
      </div>
    </div>
  );
}
