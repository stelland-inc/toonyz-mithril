'use client';

import { LogOut } from 'lucide-react';
import type { ReactNode } from 'react';
import { useMithrilAuth } from '@/components/Mithril/auth';
import { Avatar, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger, cn } from '@/ui';

/**
 * The account avatar is dark glass with violet initials, so it never reads as a
 * second gradient button next to the one filled call to action beside it.
 */
export const ACCOUNT_AVATAR_CLASS = cn(
  'bg-none bg-[linear-gradient(145deg,rgb(var(--m-surface-raised)),rgb(var(--m-canvas)))]',
  'text-brand-strong ring-1 ring-brand-strong/35',
);

type AccountMenuLabels = {
  /** Accessible name of the avatar button. */
  menu: string;
  /** Small caption above the name ("Signed in as"). */
  signedInAs: string;
  logout: string;
};

/**
 * Avatar button that opens the account menu: who is signed in, any extra
 * settings passed as children, and sign out (`logout()` from the auth context,
 * unchanged). Renders nothing while nobody is signed in.
 */
export function AccountMenu({ labels, children, className }: { labels: AccountMenuLabels; children?: ReactNode; className?: string }) {
  const { user, isAuthenticated, logout } = useMithrilAuth();
  if (!isAuthenticated || !user) return null;
  const name = user.displayName || user.email || '?';
  return (
    <Menu modal={false}>
      <MenuTrigger
        aria-label={labels.menu}
        className={cn(
          'group relative shrink-0 rounded-full outline-none transition-[box-shadow,transform] duration-200 ease-out-expo active:scale-95',
          'shadow-[0_0_0_2px_rgb(255_255_255/0.08)] hover:shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.45)]',
          'data-[state=open]:shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.85),0_0_24px_-4px_rgb(var(--m-brand)/0.8)]',
          'focus-visible:shadow-[0_0_0_2px_rgb(var(--m-brand-strong)/0.85)]',
          className,
        )}
      >
        <Avatar name={name} size="md" className={ACCOUNT_AVATAR_CLASS} />
      </MenuTrigger>
      <MenuContent className="w-[280px]">
        {/* Who is signed in */}
        <div className="relative mb-1 overflow-hidden rounded-xl px-3 py-3">
          <span
            aria-hidden
            className="pointer-events-none absolute inset-0 bg-[radial-gradient(120%_120%_at_0%_0%,rgb(var(--m-brand)/0.22),transparent_60%)]"
          />
          <div className="relative flex items-center gap-3">
            <Avatar name={name} size="lg" className={ACCOUNT_AVATAR_CLASS} />
            <div className="min-w-0">
              <p className="font-label text-[10px] uppercase tracking-[0.2em] text-brand-strong">{labels.signedInAs}</p>
              <p className="mt-0.5 truncate text-body font-semibold text-ink">{user.displayName || user.email}</p>
              {user.displayName && user.email && <p className="truncate text-small text-ink-subtle">{user.email}</p>}
            </div>
          </div>
        </div>
        {children && (
          <>
            <MenuSeparator />
            {children}
          </>
        )}
        <MenuSeparator />
        <MenuItem tone="danger" icon={<LogOut />} onSelect={() => void logout()}>
          {labels.logout}
        </MenuItem>
      </MenuContent>
    </Menu>
  );
}
