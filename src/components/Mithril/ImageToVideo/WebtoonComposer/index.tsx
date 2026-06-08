"use client";

import { Layers } from 'lucide-react';

export default function WebtoonComposer() {
  return (
    <div className="min-h-[60vh] flex items-center justify-center p-6">
      <div className="flex flex-col items-center gap-4 text-center max-w-md p-10 bg-[#211F21] border border-[#272727] rounded-xl">
        <div className="p-4 rounded-lg bg-indigo-500/10 text-indigo-400">
          <Layers className="w-10 h-10" />
        </div>
        <h2 className="text-2xl font-bold text-[#E8E8E8]">Webtoon Composer</h2>
        <p className="text-sm text-gray-500">
          Stitch reframed panels and bubble layers into a finished webtoon. Coming soon.
        </p>
      </div>
    </div>
  );
}
