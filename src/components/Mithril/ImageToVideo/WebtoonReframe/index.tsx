"use client";

import { ScrollText } from 'lucide-react';

export default function WebtoonReframe() {
  return (
    <div className="min-h-[60vh] flex items-center justify-center p-6">
      <div className="flex flex-col items-center gap-4 text-center max-w-md p-10 bg-[#211F21] border border-[#272727] rounded-xl">
        <div className="p-4 rounded-lg bg-purple-500/10 text-purple-400">
          <ScrollText className="w-10 h-10" />
        </div>
        <h2 className="text-2xl font-bold text-[#E8E8E8]">Webtoon Reframe</h2>
        <p className="text-sm text-gray-500">
          Reframe manga panels into a vertical webtoon format. Coming soon.
        </p>
      </div>
    </div>
  );
}
