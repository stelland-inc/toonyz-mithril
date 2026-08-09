"use client";

import type { ReactNode } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";

interface CollapsibleBarProps {
  title: string;
  open: boolean;
  onToggle: () => void;
  /** Right-aligned content in the header row (badges, "active" markers). */
  headerAside?: ReactNode;
  children: ReactNode;
}

/**
 * The 생성 조건 / 생성 구성 / 추가 설정 bars of the Story Adaptation stage (#594).
 * Header stays a full-width click target; the body is unmounted when collapsed
 * so nothing inside keeps running off-screen.
 */
export function CollapsibleBar({ title, open, onToggle, headerAside, children }: CollapsibleBarProps) {
  return (
    <div className="overflow-hidden rounded-lg border border-gray-200 dark:border-gray-700">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        className="flex w-full items-center gap-2 bg-gray-50 px-4 py-3 text-left transition-colors hover:bg-gray-100 dark:bg-gray-800/50 dark:hover:bg-gray-800"
      >
        {open ? (
          <ChevronDown className="h-4 w-4 shrink-0 text-gray-500" />
        ) : (
          <ChevronRight className="h-4 w-4 shrink-0 text-gray-500" />
        )}
        <span className="text-sm font-semibold text-gray-800 dark:text-gray-200">{title}</span>
        <span className="ml-auto">{headerAside}</span>
      </button>

      {open && (
        <div className="border-t border-gray-200 p-4 dark:border-gray-700">{children}</div>
      )}
    </div>
  );
}
