// @vitest-environment jsdom
import { act, renderHook } from '@testing-library/react';
import type { FormEvent } from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const push = vi.fn();
vi.mock('next/navigation', () => ({ useRouter: () => ({ push }) }));

const auth = { login: vi.fn(), register: vi.fn() };
vi.mock('@/components/Mithril/auth', () => ({ useMithrilAuth: () => auth }));

import { useLoginForm } from '../useLoginForm';

// The key stands in for the message so the tests check which message is shown.
const t = (key: string) => key;
const submitEvent = () => ({ preventDefault: vi.fn() }) as unknown as FormEvent;

function fillRegister(result: { current: ReturnType<typeof useLoginForm> }, password: string, confirm: string) {
  act(() => {
    result.current.handleTabChange('register');
    result.current.register.setEmail('a@b.co');
    result.current.register.setDisplayName('Ana');
    result.current.register.setPassword(password);
    result.current.register.setConfirmPassword(confirm);
  });
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe('login page form (ported from MithrilLoginPage)', () => {
  it('signs in with the typed credentials and goes to the redirect target', async () => {
    auth.login.mockResolvedValue({ success: true });
    const { result } = renderHook(() => useLoginForm(t, '/projects'));
    act(() => {
      result.current.login.setEmail('me@x.co');
      result.current.login.setPassword('secret123');
    });
    const e = submitEvent();
    await act(() => result.current.login.submit(e));
    expect(e.preventDefault).toHaveBeenCalled();
    expect(auth.login).toHaveBeenCalledWith('me@x.co', 'secret123');
    expect(push).toHaveBeenCalledWith('/projects');
    expect(result.current.isSubmitting).toBe(false);
  });

  it('shows the API error, or the default message, when sign-in fails', async () => {
    auth.login.mockResolvedValueOnce({ success: false, error: 'Account pending approval' });
    const { result } = renderHook(() => useLoginForm(t));
    await act(() => result.current.login.submit(submitEvent()));
    expect(result.current.error).toBe('Account pending approval');
    expect(push).not.toHaveBeenCalled();

    auth.login.mockResolvedValueOnce({ success: false });
    await act(() => result.current.login.submit(submitEvent()));
    expect(result.current.error).toBe('mithril_auth_err_login_failed');

    auth.login.mockRejectedValueOnce(new Error('network'));
    await act(() => result.current.login.submit(submitEvent()));
    expect(result.current.error).toBe('mithril_auth_err_login_error');
  });

  it('checks that passwords match before checking their length, and never calls register', async () => {
    const { result } = renderHook(() => useLoginForm(t));
    fillRegister(result, 'short', 'other');
    await act(() => result.current.register.submit(submitEvent()));
    expect(result.current.error).toBe('mithril_auth_err_password_mismatch');

    fillRegister(result, 'short', 'short');
    await act(() => result.current.register.submit(submitEvent()));
    expect(result.current.error).toBe('mithril_auth_err_password_short');
    expect(auth.register).not.toHaveBeenCalled();
  });

  it('shows the pending-approval state after registering; Back to Sign In returns to the sign-in tab', async () => {
    auth.register.mockResolvedValue({ success: true, pendingApproval: true });
    const { result } = renderHook(() => useLoginForm(t));
    fillRegister(result, 'password1', 'password1');
    await act(() => result.current.register.submit(submitEvent()));
    expect(auth.register).toHaveBeenCalledWith('a@b.co', 'password1', 'Ana');
    expect(result.current.registrationPending).toBe(true);
    expect(push).not.toHaveBeenCalled();

    act(() => result.current.backToSignIn());
    expect(result.current.registrationPending).toBe(false);
    expect(result.current.tab).toBe('login');
  });

  it('redirects when registration succeeds without approval, and shows register errors otherwise', async () => {
    auth.register.mockResolvedValueOnce({ success: true });
    const { result } = renderHook(() => useLoginForm(t, '/somewhere'));
    fillRegister(result, 'password1', 'password1');
    await act(() => result.current.register.submit(submitEvent()));
    expect(push).toHaveBeenCalledWith('/somewhere');

    auth.register.mockResolvedValueOnce({ success: false });
    await act(() => result.current.register.submit(submitEvent()));
    expect(result.current.error).toBe('mithril_auth_err_register_failed');

    auth.register.mockRejectedValueOnce(new Error('network'));
    await act(() => result.current.register.submit(submitEvent()));
    expect(result.current.error).toBe('mithril_auth_err_register_error');
  });

  it('clears the error when switching tabs; Go back to home goes to /', async () => {
    auth.login.mockResolvedValue({ success: false, error: 'Invalid credentials' });
    const { result } = renderHook(() => useLoginForm(t));
    await act(() => result.current.login.submit(submitEvent()));
    expect(result.current.error).toBe('Invalid credentials');
    act(() => result.current.handleTabChange('register'));
    expect(result.current.error).toBe('');
    expect(result.current.tab).toBe('register');

    act(() => result.current.handleGoBack());
    expect(push).toHaveBeenCalledWith('/');
  });

  it('toggles password visibility separately for each form', () => {
    const { result } = renderHook(() => useLoginForm(t));
    act(() => result.current.login.toggleShowPassword());
    expect(result.current.login.showPassword).toBe(true);
    expect(result.current.register.showPassword).toBe(false);
    act(() => result.current.register.toggleShowPassword());
    expect(result.current.register.showPassword).toBe(true);
  });
});
