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
import { BarChart3 } from "lucide-react";
import type { QaReportRollup } from "@/components/Mithril/services/firestore/types";

const RANGE_OPTIONS = [
  { value: "60m", label: "Last 60 minutes" },
  { value: "6h", label: "Last 6 hours" },
  { value: "24h", label: "Last 24 hours" },
  { value: "7d", label: "Last 7 days" },
];

function fail_rate_badge(rate: number): "destructive" | "outline" | "secondary" {
  if (rate >= 0.2) return "destructive";
  if (rate > 0) return "outline";
  return "secondary";
}

export default function QaReportReadout() {
  const [range, setRange] = useState("7d");
  const [report, setReport] = useState<QaReportRollup | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadReport = useCallback(async (selectedRange: string) => {
    try {
      setLoading(true);
      setError(null);
      const response = await fetch(`/api/monitoring/qa-report?range=${selectedRange}`);
      const data = await response.json();
      if (response.ok) {
        setReport(data as QaReportRollup);
      } else {
        setError((data as { error?: string }).error || "Failed to load QA report");
      }
    } catch {
      setError("Failed to load QA report");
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
              <BarChart3 className="w-5 h-5 text-[#619CD1]" />
              Deterministic QA Report (Path A)
            </CardTitle>
            <CardDescription>
              Per-rule violation rates from the non-blocking `qa_report` measured on completed jobs (#657).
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
        ) : report && report.rules.length > 0 ? (
          <>
            <div className="text-xs text-gray-500 mb-3">
              {report.jobs_scanned} jobs scanned · {report.jobs_with_report} with a report ·{" "}
              {report.repaired_total} auto-repaired
            </div>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Job Type</TableHead>
                  <TableHead>Rule</TableHead>
                  <TableHead>Pass</TableHead>
                  <TableHead>Warn</TableHead>
                  <TableHead>Fail</TableHead>
                  <TableHead>N/A</TableHead>
                  <TableHead>Fail Rate</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {report.rules.map((rule) => (
                  <TableRow key={`${rule.job_type}-${rule.item}`}>
                    <TableCell>{rule.job_type}</TableCell>
                    <TableCell className="font-medium">{rule.label}</TableCell>
                    <TableCell>{rule.pass}</TableCell>
                    <TableCell>{rule.warn}</TableCell>
                    <TableCell>{rule.fail}</TableCell>
                    <TableCell>{rule.not_applicable}</TableCell>
                    <TableCell>
                      <Badge variant={fail_rate_badge(rule.fail_rate)}>
                        {(rule.fail_rate * 100).toFixed(1)}%
                      </Badge>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </>
        ) : (
          <div className="text-center py-8 text-gray-500">No QA report data for this range.</div>
        )}
      </CardContent>
    </Card>
  );
}
