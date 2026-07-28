"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/shadcnUI/Card";
import { Badge } from "@/components/shadcnUI/Badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/shadcnUI/Table";
import { ClipboardCheck } from "lucide-react";
import {
  subscribeToFlaggedJudgeVerdicts,
  type FlaggedJudgeVerdict,
} from "@/components/Mithril/services/firestore/qaReview";
import { subscribeToJob, type JobQueueDocument } from "@/components/Mithril/services/firestore/jobQueue";
import type { QaGateId } from "@/components/Mithril/services/firestore/types";
import { QaReviewItemDetail } from "./QaReviewItemDetail";

const REVIEW_GATES: QaGateId[] = [
  "gate3_character_labeling_role",
  "gate4_story_adaptation_break",
  "gate7_prop_style_identity",
  "gate10_webnovel_trailer_camera",
];

const GATE_LABELS: Record<QaGateId, string> = {
  gate3_character_labeling_role: "Gate 3 — Character role",
  gate4_story_adaptation_break: "Gate 4 — Story break",
  gate7_prop_style_identity: "Gate 7 — Prop style/identity",
  gate10_webnovel_trailer_camera: "Gate 10 — Trailer camera",
};

function verdictBadgeVariant(
  verdict: FlaggedJudgeVerdict["verdict"],
): "destructive" | "outline" | "secondary" {
  if (verdict === "fail") return "destructive";
  if (verdict === "needs_human_review") return "outline";
  return "secondary";
}

function formatTimestamp(iso: string): string {
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function QaReviewQueue() {
  const [verdicts, setVerdicts] = useState<FlaggedJudgeVerdict[]>([]);
  const [jobsById, setJobsById] = useState<Record<string, JobQueueDocument | undefined>>({});
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [selectedGate, setSelectedGate] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const jobUnsubsRef = useRef<Map<string, () => void>>(new Map());

  useEffect(() => {
    const unsubscribe = subscribeToFlaggedJudgeVerdicts(
      REVIEW_GATES,
      (docs) => {
        setLoadError(null);
        setVerdicts(docs);
      },
      (error) => setLoadError(error.message),
    );
    return () => unsubscribe();
  }, []);

  // Track per-job Firestore subscriptions for the flagged jobs so the table can
  // show project_id / job type, adding/removing listeners as the flagged set changes.
  useEffect(() => {
    const currentJobIds = new Set(verdicts.map((v) => v.jobId));
    const subs = jobUnsubsRef.current;

    for (const jobId of currentJobIds) {
      if (subs.has(jobId)) continue;
      const unsub = subscribeToJob(jobId, (jobDoc) => {
        setJobsById((prev) => ({ ...prev, [jobId]: jobDoc }));
      });
      subs.set(jobId, unsub);
    }

    for (const [jobId, unsub] of subs) {
      if (!currentJobIds.has(jobId)) {
        unsub();
        subs.delete(jobId);
        setJobsById((prev) => {
          const next = { ...prev };
          delete next[jobId];
          return next;
        });
      }
    }
  }, [verdicts]);

  useEffect(() => {
    const subs = jobUnsubsRef.current;
    return () => {
      for (const unsub of subs.values()) unsub();
      subs.clear();
    };
  }, []);

  const sortedVerdicts = useMemo(
    () =>
      [...verdicts].sort(
        (a, b) => new Date(b.evaluated_at).getTime() - new Date(a.evaluated_at).getTime(),
      ),
    [verdicts],
  );

  const grouped = useMemo(() => {
    const byGate = new Map<string, FlaggedJudgeVerdict[]>();
    for (const v of sortedVerdicts) {
      const list = byGate.get(v.gate) ?? [];
      list.push(v);
      byGate.set(v.gate, list);
    }
    return byGate;
  }, [sortedVerdicts]);

  const selectedVerdict = sortedVerdicts.find(
    (v) => v.jobId === selectedJobId && v.gate === selectedGate,
  );

  return (
    <div className="space-y-6">
      <Card className="dark:bg-[#211F21] dark:border-gray-800">
        <CardHeader>
          <CardTitle className="text-2xl flex items-center gap-2">
            <ClipboardCheck className="w-6 h-6 text-[#619CD1]" />
            QA Review Queue
          </CardTitle>
          <CardDescription>
            Judge verdicts flagged fail / needs_human_review for gates 3, 4, 7, and 10.
            Selecting a row opens the detail view where a decision can be recorded.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {loadError ? (
            <div className="text-center py-8 text-red-500">
              Failed to load flagged verdicts: {loadError}. This usually means the required
              Firestore composite index (eval_scores: gate ASC, verdict ASC) hasn&apos;t been
              deployed yet — check the browser console for a link to create it.
            </div>
          ) : sortedVerdicts.length === 0 ? (
            <div className="text-center py-8 text-gray-500">
              No flagged verdicts right now.
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Gate</TableHead>
                  <TableHead>Job Type</TableHead>
                  <TableHead>Project</TableHead>
                  <TableHead>Verdict</TableHead>
                  <TableHead>Reason</TableHead>
                  <TableHead>Evaluated At</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {[...grouped.entries()].flatMap(([gate, items]) =>
                  items.map((item) => {
                    const job = jobsById[item.jobId];
                    return (
                      <TableRow
                        key={`${item.jobId}-${gate}`}
                        className="cursor-pointer hover:bg-gray-100 dark:hover:bg-gray-800/50"
                        onClick={() => {
                          setSelectedJobId(item.jobId);
                          setSelectedGate(gate);
                        }}
                      >
                        <TableCell className="font-medium">
                          {GATE_LABELS[gate as QaGateId] ?? gate}
                        </TableCell>
                        <TableCell>{job?.type ?? "…"}</TableCell>
                        <TableCell className="text-gray-500 truncate max-w-[160px]">
                          {job?.project_id ?? item.jobId}
                        </TableCell>
                        <TableCell>
                          <Badge variant={verdictBadgeVariant(item.verdict)}>
                            {item.verdict ?? "unknown"}
                          </Badge>
                        </TableCell>
                        <TableCell className="text-gray-500 truncate max-w-[320px]">
                          {item.reason ?? "—"}
                        </TableCell>
                        <TableCell className="text-gray-500 whitespace-nowrap">
                          {formatTimestamp(item.evaluated_at)}
                        </TableCell>
                      </TableRow>
                    );
                  }),
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {selectedVerdict && selectedJobId && selectedGate && (
        <QaReviewItemDetail
          verdict={selectedVerdict}
          job={jobsById[selectedJobId]}
          onClose={() => {
            setSelectedJobId(null);
            setSelectedGate(null);
          }}
        />
      )}
    </div>
  );
}
