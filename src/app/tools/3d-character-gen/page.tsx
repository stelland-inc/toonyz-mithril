import { Suspense } from "react";
import MithrilAuthGate from "@/components/Mithril/auth/MithrilAuthGate";
import ThreeDCharacterGenPage from "@/components/Tools/3dCharacterGen/3dCharacterGenPage";

export default function ThreeDCharacterGenToolPage() {
  return (
    <MithrilAuthGate>
      <Suspense fallback={<div className="p-8 text-zinc-400">Loading...</div>}>
        <ThreeDCharacterGenPage />
      </Suspense>
    </MithrilAuthGate>
  );
}
