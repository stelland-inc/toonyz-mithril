"use client";

import Link from "next/link";
import Image from "next/image";
import { MithrilAuthGate } from "@/components/Mithril/auth";
import QuickstartChatBox from "@/components/Mithril/QuickstartChatBox";

export default function VideoQuickstartPage() {
  return (
    <MithrilAuthGate>
      <div className="min-h-screen bg-black flex flex-col items-center justify-center px-6">
        <Link href="/" className="fixed top-6 left-6 z-20 opacity-90 hover:opacity-100 transition-opacity">
          <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
        </Link>
        <QuickstartChatBox />
      </div>
    </MithrilAuthGate>
  );
}
