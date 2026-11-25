"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { MithrilAuthGate } from "@/components/Mithril/auth";
import ExportScreen from "@/components/Mithril/ExportScreen";
import { useLanguage } from "@/contexts/LanguageContext";

function ExportPageContent() {
  const searchParams = useSearchParams();
  const { t } = useLanguage();
  const projectId = searchParams.get("projectId") || searchParams.get("project") || "";

  return (
    <MithrilAuthGate>
      {projectId ? (
        <ExportScreen projectId={projectId} />
      ) : (
        <div className="flex min-h-screen items-center justify-center bg-canvas px-6 font-ui text-small text-ink-muted">
          {t("mithril_studio_project_not_found")}
        </div>
      )}
    </MithrilAuthGate>
  );
}

export default function ExportPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-canvas" />}>
      <ExportPageContent />
    </Suspense>
  );
}
