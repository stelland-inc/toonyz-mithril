import { Loader2 } from "lucide-react";

/** The one "불러오는 중" state every Mithril screen shows while its data loads: a centred spinner with a short line. */
export function PageLoading({ message }: { message: string }) {
  return (
    <div role="status" aria-live="polite" className="flex flex-col items-center justify-center gap-3 py-24 text-center">
      <Loader2 className="h-7 w-7 animate-spin text-[#619CD1]" />
      <p className="text-sm text-gray-400">{message}</p>
    </div>
  );
}
