'use client';

import * as MenuPrimitive from '@radix-ui/react-dropdown-menu';
import { forwardRef, type ComponentPropsWithoutRef, type ElementRef, type ReactNode } from 'react';
import { cn } from '../lib/cn';

/**
 * Dropdown menu in the Mithril look (Radix DropdownMenu underneath: focus
 * management, arrow keys, typeahead, Escape to close). The panel matches
 * Select: glass, rounded, opening from the trigger with a short fade and scale.
 */
export const Menu = MenuPrimitive.Root;
export const MenuTrigger = MenuPrimitive.Trigger;
export const MenuGroup = MenuPrimitive.Group;

export const MenuContent = forwardRef<
  ElementRef<typeof MenuPrimitive.Content>,
  ComponentPropsWithoutRef<typeof MenuPrimitive.Content>
>(function MenuContent({ className, sideOffset = 10, align = 'end', collisionPadding = 12, ...props }, ref) {
  return (
    <MenuPrimitive.Portal>
      <MenuPrimitive.Content
        ref={ref}
        sideOffset={sideOffset}
        align={align}
        collisionPadding={collisionPadding}
        className={cn(
          // Above the header (z-40), dialogs (z-50) and the page transition bars (z-70).
          'z-[90] min-w-[240px] overflow-hidden rounded-2xl border border-line-strong p-1.5',
          'bg-surface-overlay/95 text-ink shadow-overlay backdrop-blur-xl',
          'origin-[var(--radix-dropdown-menu-content-transform-origin)]',
          'data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95',
          'data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95',
          'data-[side=bottom]:slide-in-from-top-1 data-[side=top]:slide-in-from-bottom-1',
          className,
        )}
        {...props}
      />
    </MenuPrimitive.Portal>
  );
});

type MenuItemProps = ComponentPropsWithoutRef<typeof MenuPrimitive.Item> & {
  icon?: ReactNode;
  /** Destructive actions (sign out, delete) highlight in the failure colour. */
  tone?: 'default' | 'danger';
};

export const MenuItem = forwardRef<ElementRef<typeof MenuPrimitive.Item>, MenuItemProps>(function MenuItem(
  { className, icon, tone = 'default', children, ...props },
  ref,
) {
  return (
    <MenuPrimitive.Item
      ref={ref}
      className={cn(
        'group/menu-item relative flex cursor-pointer select-none items-center gap-3 rounded-xl px-3 py-2.5 text-body text-ink-muted outline-none',
        'transition-colors duration-150 data-[disabled]:pointer-events-none data-[disabled]:opacity-40',
        '[&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:transition-colors',
        tone === 'danger'
          ? 'data-[highlighted]:bg-status-failed/10 data-[highlighted]:text-status-failed [&_svg]:text-ink-subtle data-[highlighted]:[&_svg]:text-status-failed'
          : 'data-[highlighted]:bg-white/[0.06] data-[highlighted]:text-ink [&_svg]:text-ink-subtle data-[highlighted]:[&_svg]:text-brand-strong',
        className,
      )}
      {...props}
    >
      {icon}
      {children}
    </MenuPrimitive.Item>
  );
});

export function MenuSeparator({ className }: { className?: string }) {
  return <MenuPrimitive.Separator className={cn('mx-2 my-1.5 h-px bg-line', className)} />;
}

export function MenuLabel({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <MenuPrimitive.Label className={cn('px-3 pb-1.5 pt-2 font-label text-[10px] uppercase tracking-[0.2em] text-ink-subtle', className)}>
      {children}
    </MenuPrimitive.Label>
  );
}
