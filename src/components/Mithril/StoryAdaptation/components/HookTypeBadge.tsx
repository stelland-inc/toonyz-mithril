"use client";

import type { AdaptedScene } from "../../services/firestore/types";

type HookType = AdaptedScene['hookType'];

const HOOK_TYPE_CONFIG: Record<HookType, { label: string; className: string }> = {
  opening_hook: { label: '오프닝 훅', className: 'badge badge-info badge-sm' },
  escalation:   { label: '긴장 고조', className: 'badge badge-warning badge-sm' },
  cliffhanger:  { label: '클리프행어', className: 'badge badge-error badge-outline badge-sm' },
  reveal:       { label: '반전/공개', className: 'badge badge-sm' + ' bg-purple-600 text-white border-purple-600' },
  climax:       { label: '클라이맥스', className: 'badge badge-error badge-sm' },
  resolution:   { label: '해소', className: 'badge badge-success badge-sm' },
};

interface HookTypeBadgeProps {
  hookType: HookType;
}

export function HookTypeBadge({ hookType }: HookTypeBadgeProps) {
  const config = HOOK_TYPE_CONFIG[hookType] ?? { label: hookType, className: 'badge badge-ghost badge-sm' };
  return <span className={config.className}>{config.label}</span>;
}
