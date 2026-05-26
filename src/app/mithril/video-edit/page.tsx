import { Suspense } from "react";
import { redirect } from "next/navigation";
import { getCurrentSession } from "@/lib/mithrilAuth";
import VideoInpaintEditor from "@/components/Mithril/VideoInpaint/VideoInpaintEditor";

export const dynamic = "force-dynamic";

export default async function VideoEditPage({
  searchParams,
}: {
  searchParams: Promise<{ projectId?: string }>;
}) {
  const session = await getCurrentSession();
  if (!session) redirect("/mithril/login");

  const { projectId } = await searchParams;

  return (
    <main className="min-h-screen bg-[#0a0a0a] text-white">
      <div className="border-b border-white/10 px-6 py-4">
        <div className="max-w-2xl mx-auto flex items-center gap-3">
          <a
            href="/mithril"
            className="text-white/40 hover:text-white/70 text-sm transition-colors"
          >
            ← Back
          </a>
          <span className="text-white/20">/</span>
          <h1 className="text-sm font-medium text-white">AI Video Edit</h1>
          <span className="ml-2 text-xs text-white/30 border border-white/10 rounded px-1.5 py-0.5">
            PoC
          </span>
        </div>
      </div>

      <Suspense
        fallback={
          <div className="flex items-center justify-center h-64 text-white/30 text-sm">
            Loading…
          </div>
        }
      >
        <VideoInpaintEditor projectId={projectId ?? "default"} />
      </Suspense>
    </main>
  );
}
