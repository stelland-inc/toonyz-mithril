"use client";

import { Sparkles } from "lucide-react";
import { useMithril } from "@/components/Mithril/MithrilContext";
import { Button } from "@/components/shadcnUI/Button";

/**
 * Placeholder for the guided (simple) mode flow.
 * The real GuidedFlow is built in a later PR. For now this is a centered
 * "coming soon" card with an escape hatch back to Expert mode.
 */
export default function GuidedFlow() {
  const { setUiMode } = useMithril();

  return (
    <div className="min-h-[60vh] flex items-center justify-center p-6">
      <div className="w-full max-w-md rounded-2xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-900 shadow-sm p-8 text-center">
        <div className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-full bg-[#619CD1]/10 text-[#619CD1]">
          <Sparkles size={22} />
        </div>
        <h2 className="text-lg font-semibold text-gray-900 dark:text-gray-100">
          Guided mode is coming soon
        </h2>
        <p className="mt-2 text-sm text-gray-500 dark:text-gray-400">
          A streamlined, step-by-step experience is on the way. In the meantime,
          switch to Expert mode to use the full pipeline.
        </p>
        <Button
          className="mt-6"
          onClick={() => setUiMode("expert")}
        >
          Switch to Expert mode
        </Button>
      </div>
    </div>
  );
}
