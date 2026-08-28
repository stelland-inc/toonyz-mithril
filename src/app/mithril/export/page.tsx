"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { MithrilAuthGate } from "@/components/Mithril/auth";
import ExportScreen from "@/components/Mithril/ExportScreen";

function ExportPageContent() {
  const searchParams = useSearchParams();
  const projectId = searchParams.get("projectId") || searchParams.get("project") || "";

  return (
    <MithrilAuthGate>
      {projectId ? (
        <ExportScreen projectId={projectId} />
      ) : (
        <div className="min-h-screen bg-[#0a0a0a] flex items-center justify-center text-white/40 text-sm">
          프로젝트를 찾을 수 없습니다.
        </div>
      )}
    </MithrilAuthGate>
  );
}

export default function ExportPage() {
  return (
    <Suspense fallback={<div className="min-h-screen bg-[#0a0a0a]" />}>
      <ExportPageContent />
    </Suspense>
  );
}
