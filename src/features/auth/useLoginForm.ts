'use client';

import { useRouter } from 'next/navigation';
import { useState, type FormEvent } from 'react';
import { useMithrilAuth } from '@/components/Mithril/auth';
import type { Translate } from '@/lib/i18n';

export type AuthTab = 'login' | 'register';

/**
 * Sign in / create account for `/mithril/login`, ported 1:1 from
 * `components/Mithril/auth/MithrilLoginPage.tsx`: same state, same checks in
 * the same order (passwords match, then at least 8 characters), same calls to
 * `useMithrilAuth`, same redirects. Only the messages go through `t` (their
 * English text is unchanged); errors returned by the API are shown as they come.
 */
export function useLoginForm(t: Translate, redirectTo = '/projects') {
  const [tab, setTab] = useState<AuthTab>('login');

  // Login state
  const [loginEmail, setLoginEmail] = useState('');
  const [loginPassword, setLoginPassword] = useState('');
  const [showLoginPassword, setShowLoginPassword] = useState(false);

  // Register state
  const [registerEmail, setRegisterEmail] = useState('');
  const [registerDisplayName, setRegisterDisplayName] = useState('');
  const [registerPassword, setRegisterPassword] = useState('');
  const [registerConfirmPassword, setRegisterConfirmPassword] = useState('');
  const [showRegisterPassword, setShowRegisterPassword] = useState(false);

  const [error, setError] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [registrationPending, setRegistrationPending] = useState(false);
  const router = useRouter();
  const { login, register } = useMithrilAuth();

  const handleLogin = async (e: FormEvent) => {
    e.preventDefault();
    setError('');
    setIsSubmitting(true);

    try {
      const result = await login(loginEmail, loginPassword);
      if (result.success) {
        router.push(redirectTo);
      } else {
        setError(result.error || t('mithril_auth_err_login_failed'));
      }
    } catch {
      setError(t('mithril_auth_err_login_error'));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleRegister = async (e: FormEvent) => {
    e.preventDefault();
    setError('');

    if (registerPassword !== registerConfirmPassword) {
      setError(t('mithril_auth_err_password_mismatch'));
      return;
    }

    if (registerPassword.length < 8) {
      setError(t('mithril_auth_err_password_short'));
      return;
    }

    setIsSubmitting(true);

    try {
      const result = await register(registerEmail, registerPassword, registerDisplayName);
      if (result.success && result.pendingApproval) {
        setRegistrationPending(true);
      } else if (result.success) {
        router.push(redirectTo);
      } else {
        setError(result.error || t('mithril_auth_err_register_failed'));
      }
    } catch {
      setError(t('mithril_auth_err_register_error'));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleTabChange = (newTab: AuthTab) => {
    setTab(newTab);
    setError('');
  };

  const handleGoBack = () => {
    router.push('/');
  };

  const backToSignIn = () => {
    setRegistrationPending(false);
    setTab('login');
  };

  return {
    tab,
    handleTabChange,
    login: {
      email: loginEmail,
      setEmail: setLoginEmail,
      password: loginPassword,
      setPassword: setLoginPassword,
      showPassword: showLoginPassword,
      toggleShowPassword: () => setShowLoginPassword((v) => !v),
      submit: handleLogin,
    },
    register: {
      email: registerEmail,
      setEmail: setRegisterEmail,
      displayName: registerDisplayName,
      setDisplayName: setRegisterDisplayName,
      password: registerPassword,
      setPassword: setRegisterPassword,
      confirmPassword: registerConfirmPassword,
      setConfirmPassword: setRegisterConfirmPassword,
      showPassword: showRegisterPassword,
      toggleShowPassword: () => setShowRegisterPassword((v) => !v),
      submit: handleRegister,
    },
    error,
    isSubmitting,
    registrationPending,
    backToSignIn,
    handleGoBack,
  };
}

export type LoginForm = ReturnType<typeof useLoginForm>;
