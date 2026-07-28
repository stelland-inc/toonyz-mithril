"use client";

import { useState } from "react";
import { ChevronDown, ChevronRight, Wrench } from "lucide-react";
import QaReportReadout from "./QaReportReadout";
import JudgeReportReadout from "./JudgeReportReadout";

/**
 * Collapsed-by-default wrapper around the two QA rollup readouts.
 *
 * These are calibration instruments, not a worklist: `QaReportReadout` is how
 * deterministic rules get opted into `REROLL_RULES` (#664) and
 * `JudgeReportReadout` is how judge sample rates and false-positive rates get
 * tuned (#672/#695). Neither is actionable for a reviewer, so they sit behind a
 * toggle while `QaReviewQueue` — the part someone actually acts on — stays top
 * of the tab.
 *
 * Children mount lazily on first open, then stay mounted and are hidden with
 * CSS. Both readouts fetch on mount and each rollup scans up to `scan_limit`
 * job docs, so deferring the first mount stops every visit to the QA Review tab
 * from triggering two expensive scans — while not unmounting on collapse keeps
 * the fetched rollups (and the selected range) alive across toggles instead of
 * re-scanning on every re-expand.
 */
export default function QaDiagnosticsSection() {
  const [open, setOpen] = useState(false);
  const [hasOpened, setHasOpened] = useState(false);

  const toggle = () => {
    setOpen((prev) => !prev);
    setHasOpened(true);
  };

  return (
    <div className="border rounded-lg dark:border-gray-800">
      <button
        type="button"
        onClick={toggle}
        aria-expanded={open}
        className="w-full flex items-center gap-2 px-4 py-3 text-sm font-medium text-gray-600 dark:text-gray-300 hover:text-gray-900 dark:hover:text-white transition-colors"
      >
        {open ? (
          <ChevronDown className="w-4 h-4" />
        ) : (
          <ChevronRight className="w-4 h-4" />
        )}
        <Wrench className="w-4 h-4 text-[#619CD1]" />
        Diagnostics
        <span className="font-normal text-xs text-gray-400">
          QA rule + judge gate calibration — engineering use
        </span>
      </button>

      {hasOpened && (
        <div className={`px-4 pb-4 space-y-6 ${open ? "" : "hidden"}`}>
          <QaReportReadout />
          <JudgeReportReadout />
        </div>
      )}
    </div>
  );
}
