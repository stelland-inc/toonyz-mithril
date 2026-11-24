'use client';

import * as AlertPrimitive from '@radix-ui/react-alert-dialog';
import type { ReactNode } from 'react';
import { cn } from '../lib/cn';
import { Button } from './Button';

type ConfirmDialogProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  description?: ReactNode;
  /** Shown in a tinted tile above the title. */
  icon?: ReactNode;
  confirmLabel: string;
  cancelLabel: string;
  onConfirm: () => void;
  /** `danger` for irreversible actions (delete). */
  tone?: 'danger' | 'default';
  className?: string;
};

/**
 * A question that must be answered before an action runs (Radix AlertDialog:
 * role="alertdialog", focus starts on Cancel, Escape cancels, no outside-click
 * dismissal). Labels arrive translated.
 */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  icon,
  confirmLabel,
  cancelLabel,
  onConfirm,
  tone = 'danger',
  className,
}: ConfirmDialogProps) {
  return (
    <AlertPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <AlertPrimitive.Portal>
        <AlertPrimitive.Overlay className="fixed inset-0 z-50 bg-canvas/75 backdrop-blur-md data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:animate-in data-[state=open]:fade-in-0" />
        <AlertPrimitive.Content
          className={cn(
            'fixed inset-0 z-50 m-auto h-fit w-[calc(100vw-2rem)] max-w-md rounded-3xl border border-line-strong bg-surface-overlay p-6 font-ui text-ink shadow-overlay focus:outline-none sm:p-7',
            'data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 data-[state=open]:slide-in-from-bottom-2',
            'data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95',
            className,
          )}
        >
          {icon && (
            <span
              aria-hidden
              className={cn(
                'mb-5 flex size-12 items-center justify-center rounded-2xl [&_svg]:size-[22px]',
                tone === 'danger' ? 'bg-status-failed/10 text-status-failed' : 'bg-brand-soft text-brand-strong',
              )}
            >
              {icon}
            </span>
          )}
          <AlertPrimitive.Title className="font-display text-title-lg font-medium text-ink">{title}</AlertPrimitive.Title>
          {description && <AlertPrimitive.Description className="mt-2 text-body text-ink-muted">{description}</AlertPrimitive.Description>}
          <div className="mt-7 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
            <AlertPrimitive.Cancel asChild>
              <Button variant="secondary">{cancelLabel}</Button>
            </AlertPrimitive.Cancel>
            <AlertPrimitive.Action asChild>
              <Button variant={tone === 'danger' ? 'danger' : 'primary'} onClick={onConfirm}>
                {confirmLabel}
              </Button>
            </AlertPrimitive.Action>
          </div>
        </AlertPrimitive.Content>
      </AlertPrimitive.Portal>
    </AlertPrimitive.Root>
  );
}
