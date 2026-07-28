"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/shadcnUI/Card";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/shadcnUI/Table";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/shadcnUI/Select";
import { Badge } from "@/components/shadcnUI/Badge";
import { Gavel } from "lucide-react";
import type { JudgeReportRollup } from "@/components/Mithril/services/firestore/types";

const RANGE_OPTIONS = [
  { value: "60m", label: "Last 60 minutes" },
  { value: "6h", label: "Last 6 hours" },
  { value: "24h", label: "Last 24 hours" },
  { value: "7d", label: "Last 7 days" },
];

// Below this many reviewed verdicts, an agreement rate is noise — flag it
// instead of letting a 1/1 = 100% read as calibrated (#695 acceptance).
const MIN_SAMPLE_SIZE = 5;

function fire_rate_badge(rate: number): "destructive" | "outline" | "secondary" {
  if (rate >= 0.2) return "destructive";
  if (rate > 0) return "outline";
  return "secondary";
}

function false_positive_badge(rate: number): "destructive" | "outline" | "secondary" {
  if (rate >= 0.3) return "destructive";
  if (rate > 0) return "outline";
  return "secondary";
}

function format_rate(rate: number | null, reviewed: number): string {
  if (rate === null) return "—";
  const pct = `${(rate * 100).toFixed(1)}%`;
  return reviewed < MIN_SAMPLE_SIZE ? `${pct} (n=${reviewed})` : pct;
}

export default function JudgeReportReadout() {
  const [range, setRange] = useState("7d");
  const [report, setReport] = useState<JudgeReportRollup | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadReport = useCallback(async (selectedRange: string) => {
    try {
      setLoading(true);
      setError(null);
      const response = await fetch(`/api/monitoring/judge-report?range=${selectedRange}`);
      const data = await response.json();
      if (response.ok) {
        setReport(data as JudgeReportRollup);
      } else {
        setError((data as { error?: string }).error || "Failed to load judge report");
      }
    } catch {
      setError("Failed to load judge report");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadReport(range);
  }, [range, loadReport]);

  return (
    <Card className="dark:bg-[#211F21] dark:border-gray-800">
      <CardHeader>
        <div className="flex justify-between items-start">
          <div>
            <CardTitle className="text-xl flex items-center gap-2">
              <Gavel className="w-5 h-5 text-[#619CD1]" />
              AI Check &amp; Human Agreement
            </CardTitle>
            <CardDescription>
              AI check rates, plus how often a human reviewer overruled the AI
              (released = AI false positive).
            </CardDescription>
          </div>
          <Select value={range} onValueChange={setRange}>
            <SelectTrigger className="w-44">
              <SelectValue />
            </SelectTrigger>
            <SelectContent className="z-[9999]">
              {RANGE_OPTIONS.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </CardHeader>
      <CardContent>
        {error && (
          <div className="mb-4 p-3 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm">
            {error}
          </div>
        )}

        {loading ? (
          <div className="flex justify-center py-8">
            <div className="w-8 h-8 border-4 border-[#619CD1] border-t-transparent rounded-full animate-spin" />
          </div>
        ) : report && report.gates.length > 0 ? (
          <>
            <div className="text-xs text-gray-500 mb-3">
              {report.verdicts_scanned} verdicts scanned
            </div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Job Type</TableHead>
                  <TableHead>Gate</TableHead>
                  <TableHead>Pass</TableHead>
                  <TableHead>Fail</TableHead>
                  <TableHead>Fire Rate</TableHead>
                  <TableHead>Reviewed / Flagged</TableHead>
                  <TableHead>Review Coverage</TableHead>
                  <TableHead>False Positive Rate</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {report.gates.map((g) => {
                  const flagged = g.fail + g.needs_human_review;
                  return (
                    <TableRow key={`${g.job_type}-${g.gate}`}>
                      <TableCell>{g.job_type}</TableCell>
                      <TableCell className="font-medium">{g.gate}</TableCell>
                      <TableCell>{g.pass}</TableCell>
                      <TableCell>{g.fail}</TableCell>
                      <TableCell>
                        <Badge variant={fire_rate_badge(g.fire_rate)}>
                          {(g.fire_rate * 100).toFixed(1)}%
                        </Badge>
                      </TableCell>
                      <TableCell>
                        {g.reviewed} / {flagged}
                      </TableCell>
                      <TableCell>{format_rate(g.review_coverage, flagged)}</TableCell>
                      <TableCell>
                        {g.false_positive_rate === null ? (
                          <span className="text-gray-500">—</span>
                        ) : (
                          <Badge variant={false_positive_badge(g.false_positive_rate)}>
                            {format_rate(g.false_positive_rate, g.reviewed)}
                          </Badge>
                        )}
                      </TableCell>
                    </TableRow>
                  );
                })}
              </TableBody>
            </Table>
          </>
        ) : (
          <div className="text-center py-8 text-gray-500">No judge report data for this range.</div>
        )}
      </CardContent>
    </Card>
  );
}
