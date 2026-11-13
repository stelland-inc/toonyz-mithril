'use client';

import { useSearchParams } from 'next/navigation';
import CreateProjectPage from '@/components/Mithril/CreateProjectPage';
import QuickstartChatBox from '@/components/Mithril/QuickstartChatBox';
import { MithrilAuthContext } from '@/components/Mithril/auth/MithrilAuthContext';

/**
 * /design-system/new-project — the real New Project page under a preview account, for
 * layout checks without a session (`?category=webnovel-trailer` opens the Trailer form;
 * `?picker=1` shows the /mithril/video source picker instead).
 * Do not press Start (or the IP card) here: it would create a project.
 */
export default function NewProjectPreview() {
  const picker = Boolean(useSearchParams().get('picker'));
  const auth = {
    user: { id: 'preview', email: 'creator@example.com', role: 'user', displayName: 'Preview Creator' },
    isAuthenticated: true,
    isLoading: false,
    isAdmin: false,
    login: async () => ({ success: false }),
    register: async () => ({ success: false }),
    logout: async () => {},
    refreshSession: async () => {},
  } as React.ContextType<typeof MithrilAuthContext>;
  return (
    <MithrilAuthContext.Provider value={auth}>
      {picker ? <QuickstartChatBox /> : <CreateProjectPage />}
    </MithrilAuthContext.Provider>
  );
}
