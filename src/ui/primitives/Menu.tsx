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
  { className, icon, tone = 'default', children, asChild, ...props },
  ref,
) {
  return (
    <MenuPrimitive.Item
      asChild={asChild}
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
      {/* With asChild (e.g. a Next <Link>) the child is the item; put the icon inside it. */}
      {asChild ? (
        children
      ) : (
        <>
          {icon}
          {children}
        </>
      )}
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

const choiceItemClass = cn(
  'relative flex cursor-pointer select-none items-center gap-3 rounded-xl py-2.5 pl-3 pr-10 text-body text-ink-muted outline-none',
  'transition-colors duration-150 data-[disabled]:pointer-events-none data-[disabled]:opacity-40',
  'data-[highlighted]:bg-white/[0.06] data-[highlighted]:text-ink data-[state=checked]:text-ink',
  '[&>svg]:size-4 [&>svg]:shrink-0 [&>svg]:text-ink-subtle',
);

/** A gradient check on the right, shown while the item is checked. */
function ChoiceIndicator({ children }: { children: ReactNode }) {
  return (
    <span className="absolute right-3 flex size-5 items-center justify-center" aria-hidden>
      {children}
    </span>
  );
}

const checkMark = (
  <span className="flex size-5 items-center justify-center rounded-full bg-brand-gradient text-white shadow-[0_2px_10px_-2px_rgb(var(--m-brand)/0.8)]">
    <svg viewBox="0 0 12 12" className="size-3" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round">
      <path d="M2.5 6.2 5 8.5l4.5-5" />
    </svg>
  </span>
);

type MenuCheckboxItemProps = ComponentPropsWithoutRef<typeof MenuPrimitive.CheckboxItem> & { icon?: ReactNode };

/**
 * On/off item (e.g. Expert mode). Rendered as a small switch so it reads as a
 * setting, not an action; Radix still announces it as a checkbox menu item.
 */
export const MenuCheckboxItem = forwardRef<ElementRef<typeof MenuPrimitive.CheckboxItem>, MenuCheckboxItemProps>(
  function MenuCheckboxItem({ className, icon, children, checked, ...props }, ref) {
    return (
      <MenuPrimitive.CheckboxItem ref={ref} checked={checked} className={cn(choiceItemClass, 'pr-14', className)} {...props}>
        {icon}
        <span className="min-w-0 flex-1">{children}</span>
        <span
          aria-hidden
          className={cn(
            'absolute right-3 flex h-5 w-9 items-center rounded-full p-0.5 transition-colors duration-200',
            checked ? 'bg-brand-gradient shadow-[0_2px_10px_-2px_rgb(var(--m-brand)/0.8)]' : 'bg-white/[0.12]',
          )}
        >
          <span
            className={cn(
              'size-4 rounded-full bg-white shadow transition-transform duration-200 ease-out-expo',
              checked ? 'translate-x-4' : 'translate-x-0',
            )}
          />
        </span>
      </MenuPrimitive.CheckboxItem>
    );
  },
);

export const MenuRadioGroup = MenuPrimitive.RadioGroup;

export const MenuRadioItem = forwardRef<
  ElementRef<typeof MenuPrimitive.RadioItem>,
  ComponentPropsWithoutRef<typeof MenuPrimitive.RadioItem> & { icon?: ReactNode }
>(function MenuRadioItem({ className, icon, children, ...props }, ref) {
  return (
    <MenuPrimitive.RadioItem ref={ref} className={cn(choiceItemClass, className)} {...props}>
      {icon}
      <span className="min-w-0 flex-1">{children}</span>
      <ChoiceIndicator>
        <MenuPrimitive.ItemIndicator>{checkMark}</MenuPrimitive.ItemIndicator>
      </ChoiceIndicator>
    </MenuPrimitive.RadioItem>
  );
});
