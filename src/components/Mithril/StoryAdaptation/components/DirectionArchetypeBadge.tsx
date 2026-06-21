"use client";

import type { AdaptedScene } from "../../services/firestore/types";

type DirectionArchetype = NonNullable<AdaptedScene["directionArchetype"]>;

const ARCHETYPE_CONFIG: Record<DirectionArchetype, { label: string; className: string }> = {
  pursuit:       { label: "Pursuit",       className: "border-orange-200 bg-orange-50 text-orange-700 dark:border-orange-900 dark:bg-orange-950/60 dark:text-orange-300" },
  duel:          { label: "Duel",          className: "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/60 dark:text-red-300" },
  impact:        { label: "Impact",        className: "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300" },
  journey:       { label: "Journey",       className: "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/60 dark:text-sky-300" },
  atmosphere:    { label: "Atmosphere",    className: "border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-900 dark:bg-violet-950/60 dark:text-violet-300" },
  reveal:        { label: "Reveal",        className: "border-purple-200 bg-purple-50 text-purple-700 dark:border-purple-900 dark:bg-purple-950/60 dark:text-purple-300" },
  confrontation: { label: "Confrontation", className: "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-300" },
  interrogation: { label: "Interrogation", className: "border-yellow-200 bg-yellow-50 text-yellow-700 dark:border-yellow-900 dark:bg-yellow-950/60 dark:text-yellow-300" },
  negotiation:   { label: "Negotiation",   className: "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300" },
};

interface DirectionArchetypeBadgeProps {
  archetype: DirectionArchetype;
  conformant?: boolean;
  title?: string;
}

export function DirectionArchetypeBadge({ archetype, conformant, title }: DirectionArchetypeBadgeProps) {
  const config = ARCHETYPE_CONFIG[archetype] ?? {
    label: archetype,
    className: "border-gray-200 bg-gray-50 text-gray-700 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300",
  };

  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${config.className} ${conformant ? "ring-1 ring-inset ring-current" : ""}`}
    >
      {config.label}
      {conformant && <span aria-hidden className="text-[9px] leading-none opacity-70">✓</span>}
    </span>
  );
}
