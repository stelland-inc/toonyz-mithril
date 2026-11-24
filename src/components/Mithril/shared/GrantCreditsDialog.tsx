"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/shadcnUI/Button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/shadcnUI/Dialog";
import { Input } from "@/components/shadcnUI/Input";
import { Label } from "@/components/shadcnUI/Label";
import { formatSpend, remainingUsd } from "@/lib/credits/format";
import type { CreditGrant, UserCredits } from "../services/firestore/types";

interface GrantCreditsDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The account being granted to; `null` while closed. */
  target: { id: string; displayName: string } | null;
  /** Live `user_credits` doc of the target, for the current balance line. */
  credits: UserCredits | null;
}

/**
 * Admin grant dialog (#1053 S11). Admins always work in USD (D1), so amounts here bypass the
 * credits display rate. The amount may be negative (a correction). Past grants load from the
 * admin proxy and refresh after each grant; the Users table's Balance column is live on its own.
 * The admin page is English-only, so these strings are too.
 */
export function GrantCreditsDialog({ open, onOpenChange, target, credits }: GrantCreditsDialogProps) {
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [grants, setGrants] = useState<CreditGrant[]>([]);

  const targetId = target?.id ?? null;

  const loadGrants = useCallback(async () => {
    if (!targetId) return;
    try {
      const res = await fetch(`/api/mithril/admin/credits/grants?userId=${encodeURIComponent(targetId)}`);
      const data = await res.json();
      if (res.ok) setGrants(data.grants ?? []);
    } catch {
      // The history is secondary; a failed load leaves the list as it was.
    }
  }, [targetId]);

  useEffect(() => {
    if (!open) return;
    setAmount("");
    setNote("");
    setError(null);
    setGrants([]);
    loadGrants();
  }, [open, loadGrants]);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!targetId) return;
    const value = Number(amount);
    if (!Number.isFinite(value) || value === 0) {
      setError("Enter a non-zero amount in USD (negative takes credits back).");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const res = await fetch("/api/mithril/admin/credits/grants", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ userId: targetId, amountUsd: value, note }),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.error || "Failed to grant credits");
        return;
      }
      setAmount("");
      setNote("");
      await loadGrants();
    } catch {
      setError("Failed to grant credits");
    } finally {
      setSaving(false);
    }
  }

  const remaining = remainingUsd(credits);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="dark:bg-[#211F21]">
        <form onSubmit={handleSubmit}>
          <DialogHeader>
            <DialogTitle>Grant credits</DialogTitle>
            <DialogDescription>
              {target?.displayName} — balance {remaining === null ? "none granted" : formatSpend(remaining, null)}
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-4 py-4">
            {error && (
              <div role="alert" className="p-3 rounded-md bg-red-50 dark:bg-red-900/20 text-red-600 dark:text-red-400 text-sm">
                {error}
              </div>
            )}
            <div className="grid gap-2">
              <Label htmlFor="grant-amount">Amount (USD)</Label>
              <Input
                id="grant-amount"
                type="number"
                step="0.01"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
                required
              />
              <p className="text-xs text-gray-500">Negative takes credits back. The first grant starts the balance fresh.</p>
            </div>
            <div className="grid gap-2">
              <Label htmlFor="grant-note">Note</Label>
              <Input id="grant-note" value={note} onChange={(e) => setNote(e.target.value)} />
            </div>
            <div className="grid gap-1">
              <span className="text-sm font-medium">Past grants</span>
              {grants.length === 0 ? (
                <p className="text-xs text-gray-500">None yet.</p>
              ) : (
                <ul className="max-h-40 space-y-1 overflow-y-auto text-xs text-gray-600 dark:text-gray-300">
                  {grants.map((g) => (
                    <li key={g.id} className="flex justify-between gap-3">
                      <span>
                        {new Date(g.created_at).toLocaleString()}
                        {g.note ? ` — ${g.note}` : ""}
                      </span>
                      <span className="font-mono">
                        {g.amount_usd > 0 ? "+" : ""}
                        {formatSpend(g.amount_usd, null)}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
              Close
            </Button>
            <Button type="submit" disabled={saving} className="bg-[#619CD1] hover:bg-[#4A84BA]">
              {saving ? "Granting..." : "Grant"}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
