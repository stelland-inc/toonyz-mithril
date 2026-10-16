// shadcn UI toast
"use client"
import React, { createContext, useContext, useState } from 'react';
import { Toast } from '@/components/shadcnUI/Toast';
import { Button } from '@/components/shadcnUI/Button';
import { X, CheckCircle2, AlertCircle, Info } from 'lucide-react';
import { ToastAction } from "@/components/shadcnUI/Toast";

type ToastVariant = 'default' | 'destructive' | 'success';

interface ToastProps {
    variant?: ToastVariant;
    title?: string;
    description?: string;
    duration?: number;
    action?: React.ReactNode;
    altText?: string;
}

interface Toast extends ToastProps {
    id: string;
}

interface ToastContextType {
    toasts: Toast[];
    toast: (props: ToastProps) => void;
    dismiss: (id: string) => void;
}

const ToastContext = createContext<ToastContextType | undefined>(undefined);

export function ToastProvider({ children }: { children: React.ReactNode }) {
    const [toasts, setToasts] = useState<Toast[]>([]);

    const toast = ({
        variant = 'default',
        title,
        description,
        duration = 5000,
        action,
        altText = ""
    }: ToastProps) => {
        const id = Math.random().toString(36).substring(2, 9);
        const newToast = { id, variant, title, description, duration, action, altText };

        setToasts((prevToasts) => [...prevToasts, newToast]);

        if (duration) {
            setTimeout(() => {
                dismiss(id);
            }, duration);
        }
    };

    const dismiss = (id: string) => {
        setToasts((prevToasts) => prevToasts.filter((toast) => toast.id !== id));
    };

    return (
        <ToastContext.Provider value={{ toasts, toast, dismiss }}>
            {children}
            <ToastContainer />
        </ToastContext.Provider>
    );
}

const TOAST_ICONS = {
    destructive: { Icon: AlertCircle, className: 'text-red-400' },
    success: { Icon: CheckCircle2, className: 'text-emerald-400' },
    default: { Icon: Info, className: 'text-white/50' },
} as const;

function ToastContainer() {
    const { toasts, dismiss } = useToast();

    return (
        <div className="fixed top-4 right-4 flex flex-col gap-2 max-w-sm w-full z-[999]">
            {toasts.map((toast) => {
                const { Icon, className: iconClassName } = TOAST_ICONS[toast.variant ?? 'default'];
                return (
                    <div
                        key={toast.id}
                        className="flex items-start gap-3 rounded-xl border border-white/10 bg-[#161616] p-4 shadow-[0_20px_50px_rgba(0,0,0,0.45)] transition-all duration-300"
                    >
                        <Icon className={`w-5 h-5 shrink-0 mt-0.5 ${iconClassName}`} />
                        <div className="flex-1 min-w-0">
                            {toast.title && <p className="text-sm font-semibold text-white">{toast.title}</p>}
                            {toast.description && <p className="mt-0.5 text-sm text-white/60">{toast.description}</p>}
                            {toast.action && <ToastAction className="mt-2 bg-white/5 border-white/10 text-white/80" altText={toast.altText || ""}>{toast.altText}</ToastAction>}
                        </div>
                        <Button
                            variant="ghost"
                            size="icon"
                            onClick={() => dismiss(toast.id)}
                            className="shrink-0 h-auto w-auto p-1 text-white/30 hover:text-white/70 hover:bg-white/10"
                        >
                            <X size={14} />
                        </Button>
                    </div>
                );
            })}
        </div>
    );
}

export function useToast() {
    const context = useContext(ToastContext);

    if (context === undefined) {
        throw new Error('useToast must be used within a ToastProvider');
    }

    return context;
}