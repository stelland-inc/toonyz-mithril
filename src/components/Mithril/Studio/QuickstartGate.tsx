"use client";

import { useEffect, type ReactNode } from "react";
import { useRouter } from "next/navigation";
import { useProject } from "@/contexts/ProjectContext";
import { isRc3ProjectType } from "../config/projectTypes";

/**
 * Quick-start runs A's whole pipeline automatically. An RC3 project (#991) has no auto chain,
 * so any path into `/mithril/quickstart` (homepage, create wizard, resume banner, an old link)
 * is sent to the project's stepper instead. Stage 1 picks up the staged story text there.
 * Renders `children` only for non-RC3 projects, so QuickstartIngest never mounts on RC3.
 */
export default function QuickstartGate({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { currentProject } = useProject();
  const isRc3 = isRc3ProjectType(currentProject?.projectType);

  useEffect(() => {
    if (isRc3 && currentProject?.id) {
      router.replace(`/mithril?project=${currentProject.id}`);
    }
  }, [isRc3, currentProject?.id, router]);

  if (isRc3) return null;
  return <>{children}</>;
}
