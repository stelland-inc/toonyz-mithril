"use client";

import { Sparkles } from "lucide-react";

/**
 * Shared titled placeholder card used by every guided-step shell until its real
 * logic lands in PR3–PR8. Steps remain genuinely empty/navigable for now.
 */
export default function StepPlaceholder({
  title,
  pr,
}: {
  title: string;
  pr: number;
}) {
  return (
    <div className="flex h-full items-center justify-center p-6">
      <div className="w-full max-w-md rounded-2xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-900 shadow-sm p-8 text-center">
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-[#619CD1]/10 text-[#619CD1]">
          <Sparkles size={22} />
        </div>
        <h2 className="text-lg font-semibold text-gray-900 dark:text-gray-100">
          {title}
        </h2>
        <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
          {title} — coming in PR{pr}
        </p>
      </div>
    </div>
  );
}
