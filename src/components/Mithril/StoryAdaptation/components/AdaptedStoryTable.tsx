"use client";

import { HookTypeBadge } from "./HookTypeBadge";
import type { AdaptedScene } from "../../services/firestore/types";

interface AdaptedStoryTableProps {
  scenes: AdaptedScene[];
  onUpdateScene: (index: number, field: keyof AdaptedScene, value: string) => void;
}

export function AdaptedStoryTable({ scenes, onUpdateScene }: AdaptedStoryTableProps) {
  return (
    <div className="overflow-x-auto">
      <table className="table table-sm w-full text-sm">
        <thead>
          <tr className="text-xs uppercase text-base-content/60">
            <th className="w-8">#</th>
            <th className="min-w-[140px]">씬 제목</th>
            <th className="w-28">훅 타입</th>
            <th className="min-w-[260px]">내러티브 비트</th>
            <th className="w-20 text-center">클립 수</th>
            <th className="min-w-[140px]">등장 캐릭터</th>
            <th className="min-w-[180px]">핵심 대사</th>
          </tr>
        </thead>
        <tbody>
          {scenes.map((scene, i) => (
            <tr key={i} className="hover:bg-base-200/40 align-top">
              <td className="text-base-content/40 font-mono pt-3">{i + 1}</td>
              <td className="font-medium pt-3">{scene.sceneTitle}</td>
              <td className="pt-3">
                <HookTypeBadge hookType={scene.hookType} />
              </td>
              <td>
                <textarea
                  className="textarea textarea-ghost textarea-sm w-full min-h-[72px] text-sm leading-snug resize-none focus:bg-base-200"
                  value={scene.narrativeBeat}
                  onChange={(e) => onUpdateScene(i, 'narrativeBeat', e.target.value)}
                />
              </td>
              <td className="text-center pt-3 font-mono">{scene.estimatedClipCount}</td>
              <td className="pt-3">
                <div className="flex flex-wrap gap-1">
                  {scene.charactersFeatured.map((char, ci) => (
                    <span key={ci} className="badge badge-ghost badge-sm">{char}</span>
                  ))}
                </div>
              </td>
              <td>
                <input
                  type="text"
                  className="input input-ghost input-sm w-full text-sm focus:bg-base-200"
                  value={scene.keyDialogue ?? ''}
                  placeholder="—"
                  onChange={(e) => onUpdateScene(i, 'keyDialogue', e.target.value)}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
