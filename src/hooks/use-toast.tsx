"use client";

import React, { createContext, useCallback, useContext, useMemo, useRef, useState } from 'react';
import { ToastStack, type ToastRecord, type ToastVariant } from '@/features/app/ToastStack';

interface ToastProps {
    variant?: ToastVariant;
    title?: string;
    description?: string;
    /** ms before it closes by itself (default 5000); 0 keeps it until dismissed. */
    duration?: number;
    action?: React.ReactNode;
    altText?: string;
}

type Toast = ToastRecord;

interface ToastContextType {
    toasts: Toast[];
    /** Shows a toast and returns its id. An identical toast already on screen is bumped instead. */
    toast: (props: ToastProps) => string;
    dismiss: (id: string) => void;
    /** Removes every toast. */
    clear: () => void;
}

/** Oldest toasts beyond this are dropped (the stack only ever shows a handful). */
const MAX_TOASTS = 30;

const ToastContext = createContext<ToastContextType | undefined>(undefined);

/**
 * App-wide toasts. The calling API is unchanged (`toast({ variant, title, description,
 * duration, action, altText })`); rendering lives in `ToastStack` (stacked, animated,
 * pausable, swipe to dismiss).
 */
export function ToastProvider({ children }: { children: React.ReactNode }) {
    const [toasts, setToasts] = useState<Toast[]>([]);
    const seq = useRef(0);


    // Mirror of the latest list, so `toast()` can fold repeats and return the right id
    // synchronously (state updaters run later).
    const latest = useRef<Toast[]>([]);
    const commit = useCallback((next: Toast[]) => {
        latest.current = next;
        setToasts(next);
    }, []);

    const dismissLatest = useCallback((id: string) => {
        commit(latest.current.filter((toast) => toast.id !== id));
    }, [commit]);

    const toast = useCallback(({
        variant = 'default',
        title,
        description,
        duration = 5000,
        action,
        altText = ""
    }: ToastProps) => {
        const prev = latest.current;
        // The same message again (a retry loop, a double click): fold it into the one on screen.
        const same = action == null
            ? prev.find((t) => t.variant === variant && t.title === title && t.description === description && t.action == null)
            : undefined;
        if (same) {
            commit([...prev.filter((t) => t.id !== same.id), { ...same, count: same.count + 1, bump: same.bump + 1, duration }]);
            return same.id;
        }
        const id = `t${Date.now().toString(36)}${(seq.current++).toString(36)}`;
        const next = [...prev, { id, variant, title, description, duration, action, altText, count: 1, bump: 0 }];
        commit(next.length > MAX_TOASTS ? next.slice(next.length - MAX_TOASTS) : next);
        return id;
    }, [commit]);

    const dismiss = dismissLatest;
    const clear = useCallback(() => commit([]), [commit]);

    const value = useMemo(() => ({ toasts, toast, dismiss, clear }), [toasts, toast, dismiss, clear]);

    return (
        <ToastContext.Provider value={value}>
            {children}
            <ToastStack toasts={toasts} onDismiss={dismiss} onClear={clear} />
        </ToastContext.Provider>
    );
}

export function useToast() {
    const context = useContext(ToastContext);

    if (context === undefined) {
        throw new Error('useToast must be used within a ToastProvider');
    }

    return context;
}
