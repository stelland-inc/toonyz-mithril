"use client";

import React, { createContext, useContext, useState, useEffect, useCallback, ReactNode } from 'react';
import type { MithrilUserPublic } from '@/components/Mithril/services/firestore/types';
import { hasStoredUiMode, writeUiMode } from '@/components/Mithril/hooks/useUiMode';

interface MithrilAuthContextProps {
  user: MithrilUserPublic | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  isAdmin: boolean;
  login: (email: string, password: string) => Promise<{ success: boolean; error?: string }>;
  register: (email: string, password: string, displayName: string) => Promise<{ success: boolean; pendingApproval?: boolean; error?: string }>;
  logout: () => Promise<void>;
  refreshSession: () => Promise<void>;
}

/** Exported for dev previews that need a signed-in shell without a session (see /design-system/projects). */
export const MithrilAuthContext = createContext<MithrilAuthContextProps | undefined>(undefined);

interface MithrilAuthProviderProps {
  children: ReactNode;
}

// A session check already in flight is shared instead of repeated: dev double effects and remounts used to send
// it twice at once, and on a cold server each copy waited out the same slow first request.
let sessionRequest: Promise<{ authenticated?: boolean; user?: MithrilUserPublic | null }> | null = null;
function fetchSession() {
  if (!sessionRequest) {
    sessionRequest = fetch('/api/mithril/auth/session')
      .then((response) => response.json())
      .finally(() => {
        sessionRequest = null;
      });
  }
  return sessionRequest;
}

export const MithrilAuthProvider: React.FC<MithrilAuthProviderProps> = ({ children }) => {
  const [user, setUser] = useState<MithrilUserPublic | null>(null);
  const [isLoading, setIsLoading] = useState(true);

  const refreshSession = useCallback(async () => {
    try {
      const data = await fetchSession();

      if (data.authenticated && data.user) {
        setUser(data.user);
      } else {
        setUser(null);
      }
    } catch (error) {
      console.error('Failed to refresh session:', error);
      setUser(null);
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshSession();
  }, [refreshSession]);

  // Cross-device fallback: if Firestore prefs carry a uiMode and there is no
  // local value yet, hydrate localStorage from it. localStorage wins when present
  // for immediacy, so this only fills the gap on a fresh device/browser.
  useEffect(() => {
    const remoteUiMode = user?.preferences?.uiMode;
    if (remoteUiMode && !hasStoredUiMode()) {
      writeUiMode(remoteUiMode);
    }
  }, [user]);

  const login = async (email: string, password: string): Promise<{ success: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/mithril/auth/login', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ email, password }),
      });

      const data = await response.json();

      if (!response.ok) {
        return { success: false, error: data.error || 'Login failed' };
      }

      if (data.success && data.user) {
        setUser(data.user);
        return { success: true };
      }

      return { success: false, error: 'Login failed' };
    } catch (error) {
      console.error('Login error:', error);
      return { success: false, error: 'An error occurred during login' };
    }
  };

  const register = async (email: string, password: string, displayName: string): Promise<{ success: boolean; pendingApproval?: boolean; error?: string }> => {
    try {
      const response = await fetch('/api/mithril/auth/register', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ email, password, displayName }),
      });

      const data = await response.json();

      if (!response.ok) {
        return { success: false, error: data.error || 'Registration failed' };
      }

      if (data.success && data.pendingApproval) {
        return { success: true, pendingApproval: true };
      }

      return { success: false, error: 'Registration failed' };
    } catch (error) {
      console.error('Registration error:', error);
      return { success: false, error: 'An error occurred during registration' };
    }
  };

  const logout = async (): Promise<void> => {
    try {
      await fetch('/api/mithril/auth/logout', {
        method: 'POST',
      });
    } catch (error) {
      console.error('Logout error:', error);
    } finally {
      setUser(null);
    }
  };

  const isAuthenticated = user !== null;
  const isAdmin = user?.role === 'admin';

  return (
    <MithrilAuthContext.Provider
      value={{
        user,
        isAuthenticated,
        isLoading,
        isAdmin,
        login,
        register,
        logout,
        refreshSession,
      }}
    >
      {children}
    </MithrilAuthContext.Provider>
  );
};

export const useMithrilAuth = () => {
  const context = useContext(MithrilAuthContext);
  if (!context) {
    throw new Error('useMithrilAuth must be used within a MithrilAuthProvider');
  }
  return context;
};