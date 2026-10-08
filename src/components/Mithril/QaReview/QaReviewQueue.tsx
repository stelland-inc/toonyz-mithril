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
import { Switch } from "@/components/shadcnUI/Switch";
import { Label } from "@/components/shadcnUI/Label";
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
  subscribeToHumanReviewStatus,
  type FlaggedJudgeVerdict,
} from "@/components/Mithril/services/firestore/qaReview";
import { subscribeToJob, type JobQueueDocument } from "@/components/Mithril/services/firestore/jobQueue";
import { getUserById } from "@/components/Mithril/services/firestore/mithrilUsers";
import { listProjects } from "@/components/Mithril/services/firestore/projects";
import { useMithrilAuth } from "@/components/Mithril/auth/MithrilAuthContext";
import type { HumanReviewDoc, ProjectMetadata, QaGateId } from "@/components/Mithril/services/firestore/types";
import { QaReviewItemDetail } from "./QaReviewItemDetail";

// Caps concurrent human_review listeners the same way the per-job
// subscriptions below are implicitly bounded by the flagged-verdict set —
// mirrors the read-volume caveat called out for `aggregate_judge_reports`.
const MAX_HUMAN_REVIEW_SUBSCRIPTIONS = 200;

const REVIEW_GATES: QaGateId[] = [
  "gate3_character_labeling_role",
  "gate4_story_adaptation_break",
  "gate7_prop_style_identity",
  "gate10_webnovel_trailer_camera",
  "intent",
  "identity",
];

const GATE_LABELS: Record<QaGateId, string> = {
  gate3_character_labeling_role: "Gate 3 — Character role",
  gate4_story_adaptation_break: "Gate 4 — Story break",
  gate7_prop_style_identity: "Gate 7 — Prop style/identity",
  gate10_webnovel_trailer_camera: "Gate 10 — Trailer camera",
  intent: "GPU — Shot intent",
  identity: "GPU — Character identity",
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

function reviewKey(jobId: string, gate: string): string {
  return `${jobId}:${gate}`;
}

export default function QaReviewQueue() {
  const { user } = useMithrilAuth();
  const [verdicts, setVerdicts] = useState<FlaggedJudgeVerdict[]>([]);
  const [jobsById, setJobsById] = useState<Record<string, JobQueueDocument | undefined>>({});
  const [reviewsByKey, setReviewsByKey] = useState<Record<string, HumanReviewDoc | null>>({});
  const [reviewerNamesById, setReviewerNamesById] = useState<Record<string, string | null>>({});
  const [projects, setProjects] = useState<ProjectMetadata[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [showReviewed, setShowReviewed] = useState(false);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [selectedGate, setSelectedGate] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const jobUnsubsRef = useRef<Map<string, () => void>>(new Map());
  const reviewUnsubsRef = useRef<Map<string, () => void>>(new Map());
  const fetchedReviewerIdsRef = useRef<Set<string>>(new Set());

  // Load projects for the filter dropdown, same pattern as CreditsPage.
  useEffect(() => {
    if (!user) return;
    listProjects({ id: user.id, role: user.role }).then(setProjects).catch(() => {});
  }, [user]);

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

  // One human_review listener per (job, gate) pair, capped so a large flagged
  // set can't open unbounded concurrent Firestore listeners.
  useEffect(() => {
    const subs = reviewUnsubsRef.current;
    const seen = new Set<string>();
    const pairs: Array<{ key: string; jobId: string; gate: string }> = [];
    for (const v of verdicts) {
      const key = reviewKey(v.jobId, v.gate);
      if (seen.has(key)) continue;
      seen.add(key);
      pairs.push({ key, jobId: v.jobId, gate: v.gate });
      if (pairs.length >= MAX_HUMAN_REVIEW_SUBSCRIPTIONS) break;
    }
    const currentKeys = new Set(pairs.map((p) => p.key));

    for (const { key, jobId, gate } of pairs) {
      if (subs.has(key)) continue;
      const unsub = subscribeToHumanReviewStatus(jobId, gate, (reviewDoc) => {
        setReviewsByKey((prev) => ({ ...prev, [key]: reviewDoc }));
      });
      subs.set(key, unsub);
    }

    for (const [key, unsub] of subs) {
      if (!currentKeys.has(key)) {
        unsub();
        subs.delete(key);
        setReviewsByKey((prev) => {
          const next = { ...prev };
          delete next[key];
          return next;
        });
      }
    }
  }, [verdicts]);

  useEffect(() => {
    const subs = reviewUnsubsRef.current;
    return () => {
      for (const unsub of subs.values()) unsub();
      subs.clear();
    };
  }, []);

  // Resolve reviewer_user_id -> displayName for reviewed rows, one-shot fetch
  // per uid (no live subscription needed — a reviewer's name doesn't change
  // mid-session).
  useEffect(() => {
    const fetched = fetchedReviewerIdsRef.current;
    const idsToFetch = new Set<string>();
    for (const review of Object.values(reviewsByKey)) {
      const uid = review?.reviewer_user_id;
      if (uid && !fetched.has(uid)) idsToFetch.add(uid);
    }
    if (idsToFetch.size === 0) return;

    for (const uid of idsToFetch) {
      fetched.add(uid);
      getUserById(uid)
        .then((user) => {
          setReviewerNamesById((prev) => ({ ...prev, [uid]: user?.displayName || user?.email || null }));
        })
        .catch(() => {
          setReviewerNamesById((prev) => ({ ...prev, [uid]: null }));
        });
    }
  }, [reviewsByKey]);

  const sortedVerdicts = useMemo(
    () =>
      [...verdicts].sort(
        (a, b) => new Date(b.evaluated_at).getTime() - new Date(a.evaluated_at).getTime(),
      ),
    [verdicts],
  );

  const projectFiltered = useMemo(
    () =>
      selectedProjectId
        ? sortedVerdicts.filter((v) => jobsById[v.jobId]?.project_id === selectedProjectId)
        : sortedVerdicts,
    [sortedVerdicts, selectedProjectId, jobsById],
  );

  const unreviewedCount = useMemo(
    () => projectFiltered.filter((v) => !reviewsByKey[reviewKey(v.jobId, v.gate)]).length,
    [projectFiltered, reviewsByKey],
  );

  const visibleVerdicts = useMemo(
    () =>
      showReviewed
        ? projectFiltered
        : projectFiltered.filter((v) => !reviewsByKey[reviewKey(v.jobId, v.gate)]),
    [projectFiltered, showReviewed, reviewsByKey],
  );

  const projectNameById = useMemo(
    () => new Map(projects.map((p) => [p.id, p.name])),
    [projects],
  );

  const grouped = useMemo(() => {
    const byGate = new Map<string, FlaggedJudgeVerdict[]>();
    for (const v of visibleVerdicts) {
      const list = byGate.get(v.gate) ?? [];
      list.push(v);
      byGate.set(v.gate, list);
    }
    return byGate;
  }, [visibleVerdicts]);

  const selectedVerdict = sortedVerdicts.find(
    (v) => v.jobId === selectedJobId && v.gate === selectedGate,
  );

  return (
    <div className="space-y-6">
      <Card className="dark:bg-[#211F21] dark:border-gray-800">
        <CardHeader>
          <div className="flex items-center justify-between gap-4 flex-wrap">
            <div>
              <CardTitle className="text-2xl flex items-center gap-2">
                <ClipboardCheck className="w-6 h-6 text-[#619CD1]" />
                QA Review Queue
                <Badge variant={unreviewedCount > 0 ? "destructive" : "secondary"}>
                  {unreviewedCount} unreviewed
                </Badge>
              </CardTitle>
              <CardDescription>
                Needs human review.
                Selecting a row opens the detail view where a decision can be recorded.
              </CardDescription>
            </div>
            <div className="flex items-center gap-4">
              {projects.length > 0 && (
                <select
                  value={selectedProjectId}
                  onChange={(e) => setSelectedProjectId(e.target.value)}
                  className="px-3 py-1.5 bg-[#211F21] border border-[#272727] rounded-lg text-sm text-[#E8E8E8] outline-none cursor-pointer"
                >
                  <option value="">All projects</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>{p.name}</option>
                  ))}
                </select>
              )}
              <div className="flex items-center gap-2">
                <Switch
                  id="show-reviewed"
                  checked={showReviewed}
                  onCheckedChange={setShowReviewed}
                />
                <Label htmlFor="show-reviewed" className="cursor-pointer">
                  Show reviewed
                </Label>
              </div>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          {loadError ? (
            <div className="text-center py-8 text-red-500">
              Failed to load flagged verdicts: {loadError}. This usually means the required
              Firestore composite index (eval_scores: gate ASC, verdict ASC) hasn&apos;t been
              deployed yet — check the browser console for a link to create it.
            </div>
          ) : visibleVerdicts.length === 0 ? (
            <div className="text-center py-8 text-gray-500">
              {sortedVerdicts.length === 0
                ? "No flagged verdicts right now."
                : "No unreviewed verdicts — toggle \"Show reviewed\" to see past decisions."}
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
                  <TableHead>Review</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {[...grouped.entries()].flatMap(([gate, items]) =>
                  items.map((item) => {
                    const job = jobsById[item.jobId];
                    const review = reviewsByKey[reviewKey(item.jobId, gate)];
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
                          {(job?.project_id && projectNameById.get(job.project_id)) ?? job?.project_id ?? item.jobId}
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
                        <TableCell className="text-gray-500 whitespace-nowrap">
                          {review ? (
                            <div className="flex flex-col gap-0.5 items-start">
                              <Badge variant="secondary">{review.decision}</Badge>
                              <span className="text-xs">
                                {reviewerNamesById[review.reviewer_user_id] ?? review.reviewer_user_id} ·{" "}
                                {formatTimestamp(review.reviewed_at)}
                              </span>
                            </div>
                          ) : (
                            <Badge variant="outline">unreviewed</Badge>
                          )}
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
