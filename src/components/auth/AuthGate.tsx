import { Fragment, useState, type ReactNode } from 'react';
import { useAuth } from '../../context/AuthContext';
import { AuthLayout } from './AuthLayout';
import { LoginScreen } from './LoginScreen';
import { RegisterScreen } from './RegisterScreen';
import { ShopSelectScreen } from './ShopSelectScreen';
import { VerifyEmailScreen } from './VerifyEmailScreen';
import { AcceptInvitationScreen } from './AcceptInvitationScreen';
import { extractInviteTokenFromSearch, extractVerifyTokenFromSearch } from './authValidation';

type UnauthenticatedView = 'login' | 'register' | 'verify' | 'accept_invite';

export function AuthGate({ children }: { children: ReactNode }) {
  const { status, user, shop, logout } = useAuth();
  const urlToken =
    typeof window !== 'undefined' ? extractVerifyTokenFromSearch(window.location.search) : '';
  const urlInviteToken =
    typeof window !== 'undefined' ? extractInviteTokenFromSearch(window.location.search) : '';
  const isInvitePath =
    typeof window !== 'undefined' && window.location.pathname === '/accept-invitation';
  const initialInviteToken = urlInviteToken || (isInvitePath ? urlToken : '');

  const [view, setView] = useState<UnauthenticatedView>(
    urlInviteToken || isInvitePath ? 'accept_invite' : 'login'
  );
  const [pendingEmail, setPendingEmail] = useState<string>('');
  const [pendingMessage, setPendingMessage] = useState<string | null>(null);
  const [loginNotice, setLoginNotice] = useState<string | null>(null);

  if (status === 'loading') {
    return (
      <AuthLayout title="Restoring session" subtitle="Checking your active session...">
        <div className="flex items-center justify-center py-6" role="status" aria-live="polite">
          <div className="h-7 w-7 animate-spin rounded-full border-2 border-slate-200 border-t-blue-600" />
        </div>
      </AuthLayout>
    );
  }

  if (status === 'authenticated') {
    const sessionScopeKey = `${user?.id ?? 'anon'}:${shop?.id ?? 'none'}`;
    return <Fragment key={sessionScopeKey}>{children}</Fragment>;
  }

  if (status === 'pre_auth') {
    return (
      <ShopSelectScreen
        onCancel={() => {
          void logout();
          setView('login');
        }}
      />
    );
  }

  if (view === 'register') {
    return (
      <RegisterScreen
        onGoLogin={() => {
          setLoginNotice(null);
          setView('login');
        }}
        onPendingVerification={(email, message) => {
          setPendingEmail(email);
          setPendingMessage(message);
          setView('verify');
        }}
      />
    );
  }

  if (view === 'verify') {
    return (
      <VerifyEmailScreen
        initialEmail={pendingEmail}
        initialMessage={pendingMessage}
        onVerified={message => {
          setLoginNotice(message);
          setView('login');
        }}
        onGoLogin={() => {
          setLoginNotice(null);
          setView('login');
        }}
      />
    );
  }

  if (view === 'accept_invite') {
    return (
      <AcceptInvitationScreen
        initialToken={initialInviteToken}
        onAccepted={(message, requiresVerification, email) => {
          if (requiresVerification) {
            setPendingEmail(email);
            setPendingMessage(message);
            setView('verify');
          } else {
            setLoginNotice(message);
            setView('login');
          }
        }}
        onGoLogin={() => {
          setLoginNotice(null);
          setView('login');
        }}
      />
    );
  }

  return (
    <LoginScreen
      initialNotice={loginNotice}
      onGoRegister={() => {
        setLoginNotice(null);
        setView('register');
      }}
      onGoVerify={email => {
        setPendingEmail(email ?? '');
        setPendingMessage(null);
        setView('verify');
      }}
    />
  );
}
