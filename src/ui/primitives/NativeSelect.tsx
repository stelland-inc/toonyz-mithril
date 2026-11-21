'use client';

import * as Popover from '@radix-ui/react-popover';
import { Check, ChevronDown } from 'lucide-react';
import {
  forwardRef,
  useEffect,
  useId,
  useImperativeHandle,
  useRef,
  useState,
  type KeyboardEvent,
  type SelectHTMLAttributes,
} from 'react';
import { cn } from '../lib/cn';
import { useFieldProps } from './Field';

type NativeSelectProps = Omit<SelectHTMLAttributes<HTMLSelectElement>, 'size'> & {
  /** `sm` for toolbars and dense rows (36px), `md` for forms (44px). */
  size?: 'sm' | 'md';
  /** Classes for the wrapper (width, flex sizing). */
  wrapperClassName?: string;
};

type Item = { value: string; label: string; disabled: boolean; group?: string };

/** A mouse or trackpad: our own list. Touch screens keep the phone's native picker. */
function usesFinePointer() {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia('(pointer: fine)').matches;
}

const OPEN_KEYS = [' ', 'Enter', 'ArrowDown', 'ArrowUp'];

/**
 * A dropdown that keeps a real `<select>` underneath. The select is the box you see and the
 * control assistive tech and tests use (`fireEvent.change` works); with a mouse or trackpad it
 * opens the Mithril list (glass panel, brand tint, check) instead of the system menu, and a
 * choice there is handed back to the select as a normal `change` event. Touch screens get the
 * native picker. Options come from the `<option>` children, so callers keep their markup.
 */
export const NativeSelect = forwardRef<HTMLSelectElement, NativeSelectProps>(function NativeSelect(
  { className, wrapperClassName, size = 'md', children, onMouseDown, onKeyDown, ...props },
  ref,
) {
  const fieldProps = useFieldProps(props);
  const selectRef = useRef<HTMLSelectElement>(null);
  useImperativeHandle(ref, () => selectRef.current as HTMLSelectElement);
  const anchorRef = useRef<HTMLSpanElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const listId = useId();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<Item[]>([]);
  const [active, setActive] = useState(-1);
  const [selectedValue, setSelectedValue] = useState<string | null>(null);
  const typed = useRef({ text: '', at: 0 });
  // Decided after mount, so the server render and the first client render agree.
  const [fine, setFine] = useState(false);
  useEffect(() => setFine(usesFinePointer()), []);

  const readItems = (): Item[] =>
    Array.from(selectRef.current?.options ?? []).map((option) => ({
      value: option.value,
      label: option.label || option.text,
      disabled: option.disabled,
      group: option.parentElement instanceof HTMLOptGroupElement ? option.parentElement.label : undefined,
    }));

  const openList = () => {
    const el = selectRef.current;
    if (!el || el.disabled) return;
    const next = readItems();
    const current = next.findIndex((item) => item.value === el.value);
    setItems(next);
    setSelectedValue(el.value);
    setActive(current >= 0 ? current : next.findIndex((item) => !item.disabled));
    setOpen(true);
  };

  const choose = (item: Item) => {
    const el = selectRef.current;
    if (!el || item.disabled) return;
    setOpen(false);
    if (el.value === item.value) return;
    // Hand the choice to the real select, so the caller's onChange runs exactly as for the system menu.
    el.value = item.value;
    el.dispatchEvent(new Event('change', { bubbles: true }));
  };

  const move = (from: number, step: 1 | -1) => {
    if (items.length === 0) return from;
    let i = from;
    for (let n = 0; n < items.length; n++) {
      i = (i + step + items.length) % items.length;
      if (!items[i].disabled) return i;
    }
    return from;
  };

  useEffect(() => {
    if (!open || active < 0) return;
    document.getElementById(`${listId}-${active}`)?.scrollIntoView({ block: 'nearest' });
  }, [open, active, listId]);

  const onListKeyDown = (e: KeyboardEvent<HTMLUListElement>) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((i) => move(i < 0 ? (e.key === 'ArrowDown' ? -1 : 0) : i, e.key === 'ArrowDown' ? 1 : -1));
    } else if (e.key === 'Home' || e.key === 'End') {
      e.preventDefault();
      setActive(e.key === 'Home' ? move(-1, 1) : move(items.length, -1));
    } else if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      if (active >= 0) choose(items[active]);
    } else if (e.key === 'Escape' || e.key === 'Tab') {
      if (e.key === 'Escape') e.preventDefault();
      setOpen(false);
    } else if (e.key.length === 1 && /\S/.test(e.key)) {
      // Type to jump: the next option starting with what was typed.
      const now = Date.now();
      typed.current = { text: (now - typed.current.at < 600 ? typed.current.text : '') + e.key.toLowerCase(), at: now };
      const start = Math.max(active, 0);
      for (let n = 1; n <= items.length; n++) {
        const i = (start + n) % items.length;
        if (!items[i].disabled && items[i].label.toLowerCase().startsWith(typed.current.text)) {
          setActive(i);
          break;
        }
      }
    }
  };

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Anchor asChild>
        <span ref={anchorRef} className={cn('relative inline-flex min-w-0', wrapperClassName)}>
          <select
            ref={selectRef}
            {...props}
            {...fieldProps}
            aria-expanded={fine ? open : undefined}
            onMouseDown={(e) => {
              onMouseDown?.(e);
              if (e.defaultPrevented || e.button !== 0 || !fine) return;
              e.preventDefault();
              selectRef.current?.focus();
              if (open) setOpen(false);
              else openList();
            }}
            onKeyDown={(e) => {
              onKeyDown?.(e);
              if (open && e.key === 'Escape') {
                e.preventDefault();
                setOpen(false);
                return;
              }
              if (e.defaultPrevented || !fine || !OPEN_KEYS.includes(e.key)) return;
              e.preventDefault();
              openList();
            }}
            className={cn(
              'peer w-full min-w-0 cursor-pointer appearance-none truncate border border-line bg-white/[0.025] text-ink outline-none [color-scheme:dark]',
              // flowbite's base style draws its own chevron on every `select:not([size])` as a background image; this one draws its icon.
              '!bg-none',
              'transition-[border-color,box-shadow,background-color] duration-200 ease-out-expo hover:border-line-strong hover:bg-white/[0.04]',
              'focus-visible:border-brand-strong/60 focus-visible:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]',
              'aria-expanded:border-brand-strong/60 aria-expanded:bg-white/[0.04] aria-expanded:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]',
              'disabled:cursor-not-allowed disabled:opacity-50 aria-[invalid=true]:border-status-failed/70',
              '[&>option]:bg-surface-raised [&>option]:text-ink',
              size === 'sm' ? 'h-9 rounded-lg pl-3 pr-8 text-small' : 'h-11 rounded-xl pl-3.5 pr-10 text-body',
              className,
            )}
          >
            {children}
          </select>
          <ChevronDown
            aria-hidden
            className={cn(
              'pointer-events-none absolute top-1/2 -translate-y-1/2 text-ink-muted transition-[color,transform] duration-300 ease-out-expo peer-hover:text-ink peer-focus-visible:text-brand-strong',
              open && '-translate-y-1/2 rotate-180 text-brand-strong',
              size === 'sm' ? 'right-2.5 size-3.5' : 'right-3.5 size-4',
            )}
          />
        </span>
      </Popover.Anchor>

      <Popover.Portal>
        <Popover.Content
          side="bottom"
          align="start"
          sideOffset={8}
          collisionPadding={16}
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            listRef.current?.focus();
          }}
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            selectRef.current?.focus();
          }}
          // A press on the select itself toggles; don't let it count as "outside".
          onPointerDownOutside={(e) => {
            if (anchorRef.current?.contains(e.target as Node)) e.preventDefault();
          }}
          className={cn(
            // Above dialogs (z-50) and page transition bars (z-70), like Select.
            'relative z-[90] min-w-[var(--radix-popper-anchor-width)] max-w-[min(28rem,calc(100vw-2rem))] overflow-hidden rounded-2xl border border-line-strong',
            'bg-surface-overlay/95 text-ink shadow-overlay backdrop-blur-xl outline-none',
            'data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 data-[state=open]:slide-in-from-top-1',
            'data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95',
          )}
        >
          <ul
            ref={listRef}
            role="listbox"
            tabIndex={-1}
            aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
            onKeyDown={onListKeyDown}
            className="max-h-[min(360px,var(--radix-popper-available-height))] overflow-y-auto p-1.5 outline-none [scrollbar-color:rgb(255_255_255/0.15)_transparent]"
          >
            {items.map((item, i) => {
              const selected = item.value === selectedValue;
              const groupStart = item.group && item.group !== items[i - 1]?.group;
              return (
                <li key={`${item.value}-${i}`} role="presentation">
                  {groupStart && (
                    <div className="px-3 pb-1.5 pt-2.5 font-label text-[10px] uppercase tracking-[0.2em] text-ink-subtle">{item.group}</div>
                  )}
                  <div
                    id={`${listId}-${i}`}
                    role="option"
                    aria-selected={selected}
                    aria-disabled={item.disabled || undefined}
                    onMouseEnter={() => !item.disabled && setActive(i)}
                    onMouseDown={(e) => e.preventDefault()}
                    onClick={() => choose(item)}
                    className={cn(
                      'relative flex cursor-pointer select-none items-center gap-3 rounded-xl py-2.5 pl-3 pr-10 text-small outline-none transition-colors duration-150',
                      selected
                        ? 'bg-[linear-gradient(90deg,rgb(var(--m-brand)/0.22),rgb(var(--m-brand)/0.08))] text-ink shadow-[inset_0_0_0_1px_rgb(var(--m-brand-strong)/0.35)]'
                        : 'text-ink-muted',
                      i === active && !selected && 'bg-white/[0.06] text-ink',
                      item.disabled && 'pointer-events-none opacity-40',
                    )}
                  >
                    <span className="min-w-0 flex-1 truncate">{item.label}</span>
                    {selected && (
                      <span className="absolute right-3 flex size-5 items-center justify-center rounded-full bg-brand-gradient text-white shadow-glow">
                        <Check className="size-3" strokeWidth={3} aria-hidden />
                      </span>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
});
