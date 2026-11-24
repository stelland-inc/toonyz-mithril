'use client';

import * as SelectPrimitive from '@radix-ui/react-select';
import { Check, ChevronDown, ChevronUp } from 'lucide-react';
import { Fragment, type ReactNode } from 'react';
import { cn } from '../lib/cn';
import { useFieldProps } from './Field';

export type SelectOption = {
  /** Must not be '' (Radix reserves the empty string); map "none" to a sentinel. */
  value: string;
  label: ReactNode;
  /** Optional second line under the label. */
  hint?: ReactNode;
};

export type SelectGroup = {
  /** Small uppercase heading above the group; omit for an unlabelled group. */
  label?: ReactNode;
  options: SelectOption[];
};

type SelectProps = {
  value: string;
  onValueChange: (value: string) => void;
  groups: SelectGroup[];
  /** Accessible name of the trigger. Pass translated text. */
  label: string;
  /** What the closed trigger shows; defaults to the selected option's label. */
  renderValue?: (option: SelectOption | undefined) => ReactNode;
  leading?: ReactNode;
  /** Shown, muted, while nothing is chosen (`value` matches no option, e.g. ''). */
  placeholder?: ReactNode;
  disabled?: boolean;
  className?: string;
};

/**
 * Dropdown in the Mithril look (Radix Select underneath: keyboard navigation,
 * typeahead, screen-reader semantics). The list opens below the trigger at the
 * trigger's width, in a glass panel; the chosen option carries a brand tint and
 * a check. Use instead of a native <select>.
 */
export function Select({ value, onValueChange, groups, label, renderValue, leading, placeholder, disabled, className }: SelectProps) {
  const selected = groups.flatMap((g) => g.options).find((o) => o.value === value);
  // Inside a <Field>, the trigger takes the field's id so its visible label points at it.
  const fieldProps = useFieldProps({});
  return (
    <SelectPrimitive.Root value={value} onValueChange={onValueChange} disabled={disabled}>
      <SelectPrimitive.Trigger
        {...fieldProps}
        aria-label={label}
        className={cn(
          'group flex h-12 w-full items-center gap-3 rounded-xl border border-line bg-white/[0.025] px-3.5 text-left text-body text-ink outline-none',
          'transition-[border-color,box-shadow,background-color] duration-200 hover:border-line-strong hover:bg-white/[0.04]',
          'focus-visible:border-brand-strong/60 focus-visible:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]',
          'data-[state=open]:border-brand-strong/60 data-[state=open]:bg-white/[0.04] data-[state=open]:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]',
          'disabled:pointer-events-none disabled:opacity-50',
          className,
        )}
      >
        {leading}
        <span className="min-w-0 flex-1 truncate">
          {/* Radix needs <Value> mounted to track the selection; we render our own content. */}
          <SelectPrimitive.Value
            aria-label={typeof selected?.label === 'string' ? selected.label : undefined}
            placeholder={placeholder != null ? <span className="text-ink-subtle">{placeholder}</span> : undefined}
          >
            {renderValue ? renderValue(selected) : selected?.label}
          </SelectPrimitive.Value>
        </span>
        <SelectPrimitive.Icon asChild>
          <ChevronDown
            className="size-4 shrink-0 text-ink-muted transition-transform duration-300 ease-out-expo group-data-[state=open]:rotate-180"
            aria-hidden
          />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>

      <SelectPrimitive.Portal>
        <SelectPrimitive.Content
          position="popper"
          side="bottom"
          align="start"
          sideOffset={8}
          collisionPadding={16}
          className={cn(
            // Above the dialog layers (z-50) and the page transition bars (z-70).
            'relative z-[90] w-[var(--radix-select-trigger-width)] overflow-hidden rounded-2xl border border-line-strong',
            'max-h-[min(360px,var(--radix-select-content-available-height))]',
            'bg-surface-overlay/95 text-ink shadow-overlay backdrop-blur-xl',
            'data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 data-[state=open]:slide-in-from-top-1',
            'data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95',
          )}
        >
          <SelectPrimitive.ScrollUpButton className="flex h-7 items-center justify-center text-ink-muted">
            <ChevronUp className="size-4" aria-hidden />
          </SelectPrimitive.ScrollUpButton>
          <SelectPrimitive.Viewport className="p-1.5">
            {groups.map((group, gi) => (
              <Fragment key={gi}>
                {gi > 0 && <SelectPrimitive.Separator className="mx-2 my-1.5 h-px bg-line" />}
                <SelectPrimitive.Group>
                  {group.label && (
                    <SelectPrimitive.Label className="px-3 pb-1.5 pt-2.5 font-label text-[10px] uppercase tracking-[0.2em] text-ink-subtle">
                      {group.label}
                    </SelectPrimitive.Label>
                  )}
                  {group.options.map((option) => (
                    <SelectItem key={option.value} option={option} />
                  ))}
                </SelectPrimitive.Group>
              </Fragment>
            ))}
          </SelectPrimitive.Viewport>
          <SelectPrimitive.ScrollDownButton className="flex h-7 items-center justify-center text-ink-muted">
            <ChevronDown className="size-4" aria-hidden />
          </SelectPrimitive.ScrollDownButton>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}

function SelectItem({ option }: { option: SelectOption }) {
  return (
    <SelectPrimitive.Item
      value={option.value}
      className={cn(
        'group/item relative flex cursor-pointer select-none items-center gap-3 rounded-xl py-2.5 pl-3 pr-10 text-body text-ink-muted outline-none',
        'transition-colors duration-150',
        'data-[highlighted]:bg-white/[0.06] data-[highlighted]:text-ink',
        // Chosen option: brand tint, a thin brand edge and full-strength text.
        'data-[state=checked]:bg-[linear-gradient(90deg,rgb(var(--m-brand)/0.22),rgb(var(--m-brand)/0.08))] data-[state=checked]:text-ink',
        'data-[state=checked]:shadow-[inset_0_0_0_1px_rgb(var(--m-brand-strong)/0.35)]',
        'data-[disabled]:pointer-events-none data-[disabled]:opacity-40',
      )}
    >
      <span className="min-w-0 flex-1">
        <SelectPrimitive.ItemText>{option.label}</SelectPrimitive.ItemText>
        {option.hint && <span className="mt-0.5 block truncate text-small text-ink-subtle">{option.hint}</span>}
      </span>
      <SelectPrimitive.ItemIndicator className="absolute right-3 flex size-5 items-center justify-center rounded-full bg-brand-gradient text-white shadow-glow animate-in zoom-in-50 fade-in-0 duration-200">
        <Check className="size-3" strokeWidth={3} aria-hidden />
      </SelectPrimitive.ItemIndicator>
    </SelectPrimitive.Item>
  );
}
