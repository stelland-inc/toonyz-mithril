"use client";

import { useEffect, useRef } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Loader2 } from "lucide-react";
import { useMithril } from "@/components/Mithril/MithrilContext";

/**
 * Simple-mode entry rendered by `Mithril.tsx`'s mode switch.
 *
 * Guided mode now lives at the dedicated `/mithril/studio` route (the
 * GuidedFlow stepper shell). When the user flips the header toggle to
 * simple/guided mode on `/mithril`, this redirects them to the studio route,
 * preserving the current project id. The real guided UI is built there.
 */
export default function GuidedFlow() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { currentProjectId } = useMithril();
  const redirectedRef = useRef(false);

  useEffect(() => {
    if (redirectedRef.current) return;
    const projectId = currentProjectId ?? searchParams.get("project") ?? undefined;
    redirectedRef.current = true;
    const suffix = projectId ? `?project=${projectId}` : "";
    router.replace(`/mithril/studio${suffix}`);
  }, [currentProjectId, searchParams, router]);

  return (
    <div className="min-h-[60vh] flex items-center justify-center p-6">
      <div className="flex flex-col items-center gap-4">
        <Loader2 className="w-8 h-8 animate-spin text-[#619CD1]" />
        <p className="text-gray-500 dark:text-gray-400">Opening guided studio…</p>
      </div>
    </div>
  );
}
