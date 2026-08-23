"use client";

import { useState, useEffect } from "react";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

interface JobTypeMetrics {
  completed: number;
  failed: number;
  cancelled: number;
  failure_rate: number | null;
  processing_p50_seconds: number | null;
  processing_p95_seconds: number | null;
  queue_wait_p50_seconds: number | null;
  queue_wait_p95_seconds: number | null;
  errors: Record<string, number>;
}

interface JobMetricsData {
  range: string;
  job_types: Record<string, JobTypeMetrics>;
  queue_depth: number;
  dlq_size: number | null;
  oldest_pending_job_age_seconds: number | null;
}

interface ProviderCallStats {
  count: number;
  success: number;
  failure: number;
  p50_seconds: number | null;
  p95_seconds: number | null;
}

interface ProviderMetrics {
  submit_count: number;
  success_count: number;
  failure_count: number;
  success_rate: number | null;
  errors: Record<string, number>;
  submit_to_complete_p50_seconds: number | null;
  submit_to_complete_p95_seconds: number | null;
  calls: Record<string, ProviderCallStats>;
}

interface ProviderMetricsData {
  range: string;
  providers: Record<string, ProviderMetrics>;
}

type RangeKey = "60m" | "6h" | "24h" | "7d";

// ---------------------------------------------------------------------------
// Config
// ---------------------------------------------------------------------------

const RANGE_PRESETS: { label: string; key: RangeKey }[] = [
  { label: "1 hour", key: "60m" },
  { label: "6 hours", key: "6h" },
  { label: "Today", key: "24h" },
  { label: "7 days", key: "7d" },
];

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function formatSeconds(value: number | null): string {
  if (value === null || value === undefined) return "—";
  if (value < 60) return `${value.toFixed(1)}s`;
  if (value < 3600) return `${(value / 60).toFixed(1)}m`;
  return `${(value / 3600).toFixed(1)}h`;
}

function formatPercent(value: number | null): string {
  if (value === null || value === undefined) return "—";
  return `${(value * 100).toFixed(1)}%`;
}

function formatAge(value: number | null): string {
  if (value === null || value === undefined) return "None waiting";
  return formatSeconds(value);
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export default function JobHealthPanel() {
  const [activeRange, setActiveRange] = useState<RangeKey>("60m");
  const [data, setData] = useState<JobMetricsData | null>(null);
  const [loading, setLoading] = useState(true);
  const [refetching, setRefetching] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [providerData, setProviderData] = useState<ProviderMetricsData | null>(null);
  const [providerLoading, setProviderLoading] = useState(true);
  const [providerError, setProviderError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;

    async function fetchProviderMetrics() {
      setProviderLoading(true);
      setProviderError(null);
      try {
        const res = await fetch(`/api/monitoring/provider-metrics?range=${activeRange}`);
        const json = await res.json();
        if (!res.ok) {
          throw new Error(json.error ?? "Failed to fetch provider metrics");
        }
        if (!cancelled) setProviderData(json as ProviderMetricsData);
      } catch (err) {
        if (!cancelled) setProviderError(err instanceof Error ? err.message : "Unknown error");
      } finally {
        if (!cancelled) setProviderLoading(false);
      }
    }

    fetchProviderMetrics();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeRange]);

  useEffect(() => {
    let cancelled = false;

    async function fetchMetrics() {
      if (data) {
        setRefetching(true);
      } else {
        setLoading(true);
      }
      setError(null);

      try {
        const res = await fetch(`/api/monitoring/job-metrics?range=${activeRange}`);
        const json = await res.json();
        if (!res.ok) {
          throw new Error(json.error ?? "Failed to fetch job metrics");
        }
        if (!cancelled) setData(json as JobMetricsData);
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Unknown error");
      } finally {
        if (!cancelled) {
          setLoading(false);
          setRefetching(false);
        }
      }
    }

    fetchMetrics();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeRange]);

  const jobTypes = data ? Object.entries(data.job_types).sort(([a], [b]) => a.localeCompare(b)) : [];
  const providers = providerData
    ? Object.entries(providerData.providers).sort(([a], [b]) => a.localeCompare(b))
    : [];

  return (
    <div className="mb-8">
      {/* Header row */}
      <div className="flex items-center justify-between py-6">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-[#E8E8E8]">
            Job Health
          </h2>
          <p className="text-sm text-gray-500 mt-1">
            Terminal job outcomes and queue latency, per job type.
          </p>
        </div>

        {/* Time range pills */}
        <div className="flex items-center gap-1 p-1 bg-[#211F21] border border-[#272727] rounded-lg">
          {RANGE_PRESETS.map(({ label, key }) => (
            <button
              key={key}
              onClick={() => setActiveRange(key)}
              className={`px-4 py-1.5 rounded-md text-sm font-medium transition-colors ${
                activeRange === key
                  ? "bg-[#619CD1] text-white hover:bg-[#4A84BA]"
                  : "text-gray-400 hover:text-[#E8E8E8]"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {error ? (
        <div className="p-4 rounded-lg bg-red-900/20 border border-red-800 text-red-400 text-sm mb-6">
          {error}
        </div>
      ) : null}

      {/* Global stat cards */}
      <div className="grid grid-cols-3 gap-4 mb-6">
        <div className="flex flex-col gap-2 p-6 bg-[#211F21] border border-[#272727] rounded-xl">
          <span className="text-xs font-medium text-gray-500 uppercase tracking-widest">
            Queue depth
          </span>
          <span className="text-4xl font-bold tracking-tight text-[#E8E8E8]">
            {loading ? "—" : (data?.queue_depth ?? "—")}
          </span>
        </div>
        <div className="flex flex-col gap-2 p-6 bg-[#211F21] border border-[#272727] rounded-xl">
          <span className="text-xs font-medium text-gray-500 uppercase tracking-widest">
            DLQ size
          </span>
          <span className="text-4xl font-bold tracking-tight text-[#E8E8E8]">
            {loading ? "—" : (data?.dlq_size ?? "—")}
          </span>
        </div>
        <div className="flex flex-col gap-2 p-6 bg-[#211F21] border border-[#272727] rounded-xl">
          <span className="text-xs font-medium text-gray-500 uppercase tracking-widest">
            Oldest pending job
          </span>
          <span className="text-4xl font-bold tracking-tight text-[#E8E8E8]">
            {loading ? "—" : formatAge(data?.oldest_pending_job_age_seconds ?? null)}
          </span>
        </div>
      </div>

      {/* Per-job-type table */}
      <div
        className={`bg-[#211F21] border border-[#272727] rounded-xl overflow-hidden transition-opacity duration-200 ${refetching ? "opacity-50" : "opacity-100"}`}
      >
        <div className="px-6 py-5 border-b border-[#272727]">
          <span className="text-[15px] font-semibold text-[#E8E8E8]">
            Per job type
          </span>
        </div>

        {loading ? (
          <div className="flex justify-center items-center h-[200px]">
            <div className="w-8 h-8 border-4 border-[#619CD1] border-t-transparent rounded-full animate-spin" />
          </div>
        ) : jobTypes.length === 0 ? (
          <div className="flex justify-center items-center h-[120px] text-gray-500 text-sm">
            No terminal jobs in this range
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-gray-500 text-xs uppercase tracking-wider">
                  <th className="px-6 py-3 font-medium">Job type</th>
                  <th className="px-6 py-3 font-medium">Completed</th>
                  <th className="px-6 py-3 font-medium">Failed</th>
                  <th className="px-6 py-3 font-medium">Cancelled</th>
                  <th className="px-6 py-3 font-medium">Failure rate</th>
                  <th className="px-6 py-3 font-medium">Processing p50 / p95</th>
                  <th className="px-6 py-3 font-medium">Queue wait p50 / p95</th>
                </tr>
              </thead>
              <tbody>
                {jobTypes.map(([jobType, metrics]) => (
                  <tr key={jobType} className="border-t border-[#272727]">
                    <td className="px-6 py-3 font-medium text-[#E8E8E8]">{jobType}</td>
                    <td className="px-6 py-3 text-gray-300">{metrics.completed}</td>
                    <td className="px-6 py-3 text-gray-300">{metrics.failed}</td>
                    <td className="px-6 py-3 text-gray-300">{metrics.cancelled}</td>
                    <td
                      className={`px-6 py-3 font-medium ${
                        (metrics.failure_rate ?? 0) > 0.1 ? "text-red-400" : "text-gray-300"
                      }`}
                    >
                      {formatPercent(metrics.failure_rate)}
                    </td>
                    <td className="px-6 py-3 text-gray-300">
                      {formatSeconds(metrics.processing_p50_seconds)} / {formatSeconds(metrics.processing_p95_seconds)}
                    </td>
                    <td className="px-6 py-3 text-gray-300">
                      {formatSeconds(metrics.queue_wait_p50_seconds)} / {formatSeconds(metrics.queue_wait_p95_seconds)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Per-provider table (#787) */}
      <div className="bg-[#211F21] border border-[#272727] rounded-xl overflow-hidden mt-6">
        <div className="px-6 py-5 border-b border-[#272727]">
          <span className="text-[15px] font-semibold text-[#E8E8E8]">
            Per provider
          </span>
          <p className="text-xs text-gray-500 mt-1">
            One row per submit-to-terminal attempt to that provider — job-level retries count separately.
          </p>
        </div>

        {providerError ? (
          <div className="p-4 text-red-400 text-sm">{providerError}</div>
        ) : providerLoading ? (
          <div className="flex justify-center items-center h-[160px]">
            <div className="w-8 h-8 border-4 border-[#619CD1] border-t-transparent rounded-full animate-spin" />
          </div>
        ) : providers.length === 0 ? (
          <div className="flex justify-center items-center h-[100px] text-gray-500 text-sm">
            No provider attempts in this range
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-gray-500 text-xs uppercase tracking-wider">
                  <th className="px-6 py-3 font-medium">Provider</th>
                  <th className="px-6 py-3 font-medium">Attempts</th>
                  <th className="px-6 py-3 font-medium">Success rate</th>
                  <th className="px-6 py-3 font-medium">Top errors</th>
                  <th className="px-6 py-3 font-medium">Request p50 / p95</th>
                  <th className="px-6 py-3 font-medium">Submit-to-complete p50 / p95</th>
                </tr>
              </thead>
              <tbody>
                {providers.map(([providerId, metrics]) => {
                  const submitCall = metrics.calls?.submit;
                  const topErrors = Object.entries(metrics.errors)
                    .sort(([, a], [, b]) => b - a)
                    .slice(0, 2)
                    .map(([code, count]) => `${code} (${count})`)
                    .join(", ");
                  return (
                    <tr key={providerId} className="border-t border-[#272727]">
                      <td className="px-6 py-3 font-medium text-[#E8E8E8]">{providerId}</td>
                      <td className="px-6 py-3 text-gray-300">{metrics.submit_count}</td>
                      <td
                        className={`px-6 py-3 font-medium ${
                          metrics.success_rate !== null && metrics.success_rate < 0.9
                            ? "text-red-400"
                            : "text-gray-300"
                        }`}
                      >
                        {formatPercent(metrics.success_rate)}
                      </td>
                      <td className="px-6 py-3 text-gray-300">{topErrors || "—"}</td>
                      <td className="px-6 py-3 text-gray-300">
                        {formatSeconds(submitCall?.p50_seconds ?? null)} / {formatSeconds(submitCall?.p95_seconds ?? null)}
                      </td>
                      <td className="px-6 py-3 text-gray-300">
                        {formatSeconds(metrics.submit_to_complete_p50_seconds)} / {formatSeconds(metrics.submit_to_complete_p95_seconds)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
