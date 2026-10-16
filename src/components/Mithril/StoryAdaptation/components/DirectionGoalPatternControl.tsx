"use client";

import { useState, useRef, useEffect } from "react";
import { ChevronDown } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import type { DirectionGoal } from "../../config/directionGrammar";
import { getPatternsByGoal, getPattern } from "../../config/directionGrammar";
import { Button } from "@/components/shadcnUI/Button";

const GOAL_CONFIG: Record<DirectionGoal, { labelKey: TranslationKey; className: string }> = {
  shock:   { labelKey: "story_adaptation_goal_shock",   className: "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/60 dark:text-red-300" },
  tension: { labelKey: "story_adaptation_goal_tension", className: "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-300" },
  emotion: { labelKey: "story_adaptation_goal_emotion", className: "border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-900 dark:bg-violet-950/60 dark:text-violet-300" },
};

const GOAL_ORDER: DirectionGoal[] = ["shock", "tension", "emotion"];

interface Props {
  goal?: DirectionGoal;
  patternId?: string;
  onChange?: (goal: DirectionGoal, patternId: string) => void;
}

export function DirectionGoalPatternControl({ goal, patternId, onChange }: Props) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const [pendingGoal, setPendingGoal] = useState<DirectionGoal | undefined>(undefined);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const handler = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [open]);

  const pattern = goal && patternId ? getPattern(patternId) : undefined;
  const config = goal ? GOAL_CONFIG[goal] : null;

  const handleChipClick = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!onChange) return;
    setPendingGoal(goal);
    setOpen((v) => !v);
  };

  const handleGoalChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    e.stopPropagation();
    setPendingGoal(e.target.value as DirectionGoal);
  };

  const handlePatternChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    e.stopPropagation();
    if (!pendingGoal || !e.target.value || !onChange) return;
    onChange(pendingGoal, e.target.value);
    setOpen(false);
  };

  const patternsForGoal = pendingGoal ? getPatternsByGoal(pendingGoal) : [];

  return (
    <div
      ref={ref}
      className="relative"
      onClick={(e) => e.stopPropagation()}
    >
      <Button
        type="button"
        variant="ghost"
        onClick={handleChipClick}
        title={pattern?.mithrilUsage}
        className={`h-auto gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
          config
            ? `${config.className} hover:opacity-80`
            : "border-gray-200 bg-gray-50 text-gray-500 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-400 hover:opacity-80"
        } ${onChange ? "cursor-pointer" : "cursor-default"}`}
      >
        {goal && patternId && config
          ? `${t(config.labelKey)} · ${patternId}`
          : t("story_adaptation_goal_none")}
        {onChange && <ChevronDown className="h-2.5 w-2.5 opacity-60" />}
      </Button>

      {open && onChange && (
        <div
          className="absolute right-0 top-full z-50 mt-1 w-52 rounded-lg border border-gray-200 bg-white shadow-lg dark:border-gray-700 dark:bg-gray-900 p-2 space-y-2"
          onClick={(e) => e.stopPropagation()}
        >
          <select
            value={pendingGoal ?? ""}
            onChange={handleGoalChange}
            className="w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200"
          >
            <option value="" disabled>{t("story_adaptation_goal_select")}</option>
            {GOAL_ORDER.map((goalId) => (
              <option key={goalId} value={goalId}>{t(GOAL_CONFIG[goalId].labelKey)}</option>
            ))}
          </select>

          {pendingGoal && (
            <select
              defaultValue=""
              onChange={handlePatternChange}
              className="w-full rounded border border-gray-300 bg-white px-2 py-1 text-xs dark:border-gray-600 dark:bg-gray-800 dark:text-gray-200"
            >
              <option value="" disabled>{t("story_adaptation_pattern_select")}</option>
              {patternsForGoal.map((p) => (
                <option key={p.id} value={p.id} title={p.mithrilUsage}>
                  {p.id} — {p.patternName}
                </option>
              ))}
            </select>
          )}
        </div>
      )}
    </div>
  );
}
