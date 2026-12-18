"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { StyleProfile } from "../services/firestore/types";
import { Check, CloudOff, ImagePlus, Loader2, Palette, X } from "lucide-react";
import { Button, Field, Textarea } from "@/ui";
import { Disclosure } from "@/features/studio/Workspace";

interface StyleProfilePanelProps {
  projectId: string;
  profile: StyleProfile | null;
  onSave: (anchors: string[], styleRules: string) => Promise<void>;
  /** Open from the start, where it is a page of its own. */
  defaultOpen?: boolean;
}

const MAX_ANCHORS = 4;

export default function StyleProfilePanel({
  projectId,
  profile,
  onSave,
  defaultOpen = false,
}: StyleProfilePanelProps) {
  const { t } = useLanguage();
  const [isOpen, setIsOpen] = useState(defaultOpen);
  const [anchors, setAnchors] = useState<string[]>(profile?.anchors ?? []);
  const [styleRules, setStyleRules] = useState(profile?.styleRules ?? "");
  const [isSaving, setIsSaving] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Handoff P1-7: the save's honest state (Saving, Saved, Couldn't save · Try again), the values a failed save keeps
  // for Try again, and an edit typed just before leaving the step is still written (flushed on unmount).
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");
  const pendingRef = useRef<{ anchors: string[]; rules: string } | null>(null);
  const failedRef = useRef<{ anchors: string[]; rules: string } | null>(null);

  // Sync when profile prop changes (e.g. after initial load), never over an edit not saved yet.
  useEffect(() => {
    if (pendingRef.current || failedRef.current) return;
    setAnchors(profile?.anchors ?? []);
    setStyleRules(profile?.styleRules ?? "");
  }, [profile]);

  // Saves can overlap (a typed rule and an image upload): only the newest one decides what the panel says and what
  // Try again writes, so an older save that fails late never brings back values the person already changed.
  const saveSeqRef = useRef(0);
  const save = useCallback(
    async (nextAnchors: string[], nextRules: string) => {
      const seq = ++saveSeqRef.current;
      pendingRef.current = null;
      setIsSaving(true);
      setSaveState("saving");
      setError(null);
      try {
        await onSave(nextAnchors, nextRules);
        if (seq !== saveSeqRef.current) return;
        failedRef.current = null;
        setSaveState("saved");
      } catch (err) {
        console.warn("[style profile] save failed", err);
        if (seq !== saveSeqRef.current) return;
        // A plain sentence; the field keeps what was typed, and Try again writes it.
        failedRef.current = { anchors: nextAnchors, rules: nextRules };
        setSaveState("error");
      } finally {
        if (seq === saveSeqRef.current) setIsSaving(false);
      }
    },
    [onSave]
  );

  // Leaving the step writes what is not saved yet: an edit still waiting, or one whose save failed (one more try).
  const onSaveRef = useRef(onSave);
  onSaveRef.current = onSave;
  useEffect(
    () => () => {
      if (debounceRef.current) clearTimeout(debounceRef.current);
      const unsaved = pendingRef.current ?? failedRef.current;
      if (unsaved) {
        void onSaveRef.current(unsaved.anchors, unsaved.rules).catch((err) =>
          console.warn("[style profile] the edit left on the page could not be saved", err)
        );
      }
    },
    []
  );

  const handleRulesChange = (value: string) => {
    setStyleRules(value);
    setSaveState("idle");
    pendingRef.current = { anchors, rules: value };
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      const pending = pendingRef.current;
      if (pending) void save(pending.anchors, pending.rules);
    }, 500);
  };

  const retrySave = () => {
    const failed = failedRef.current;
    if (failed) void save(failed.anchors, failed.rules);
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = Array.from(e.target.files ?? []);
    if (files.length === 0) return;
    const remaining = MAX_ANCHORS - anchors.length;
    const toUpload = files.slice(0, remaining);
    setIsUploading(true);
    setError(null);

    try {
      const uploaded: string[] = [];
      for (const file of toUpload) {
        const base64 = await toBase64(file);
        const res = await fetch("/api/prop-design/style-anchors/upload", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ projectId, image: base64 }),
        });
        if (!res.ok) {
          const data = await res.json().catch(() => ({}));
          throw new Error(data.error || `${t("propdesigner_upload_failed_status_prefix")}${res.status}${t("propdesigner_upload_failed_status_suffix")}`);
        }
        const data = await res.json();
        uploaded.push(data.url);
      }
      const nextAnchors = [...anchors, ...uploaded];
      setAnchors(nextAnchors);
      await save(nextAnchors, styleRules);
    } catch (e) {
      // The server's or the browser's own words stay in the console; the panel says what failed in the page language.
      console.warn("[style profile] upload failed", e);
      setError(e instanceof Error && /failed to fetch|network/i.test(e.message) ? t("error_network") : t("propdesigner_upload_failed"));
    } finally {
      setIsUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const removeAnchor = async (index: number) => {
    const nextAnchors = anchors.filter((_, i) => i !== index);
    setAnchors(nextAnchors);
    await save(nextAnchors, styleRules);
  };

  const anchorCount = anchors.length;

  return (
    <Disclosure
      title={t("propdesigner_style_profile")}
      icon={Palette}
      open={isOpen}
      onOpenChange={setIsOpen}
      bodyClassName="space-y-5 p-5"
      aside={
        <span className="flex items-center gap-2">
          {isSaving && (
            <span role="status" className="inline-flex items-center gap-1 text-[11px] text-ink-subtle">
              <Loader2 aria-hidden className="size-3 animate-spin motion-reduce:animate-none" />
              {t("propdesigner_saving")}
            </span>
          )}
          {!isSaving && saveState === "saved" && (
            <span role="status" className="inline-flex items-center gap-1 text-[11px] text-status-completed" data-testid="style-saved">
              <Check aria-hidden className="size-3" />
              {t("story_setup_saved")}
            </span>
          )}
          {!isSaving && saveState === "error" && (
            <span role="status" className="inline-flex items-center gap-1 text-[11px] text-status-failed" data-testid="style-save-failed">
              <CloudOff aria-hidden className="size-3" />
              {t("style_save_failed_short")}
            </span>
          )}
          {anchorCount > 0 && (
            <span className="rounded-full border border-line bg-white/[0.04] px-2 py-0.5 text-[11px] font-medium tabular-nums text-ink-muted">
              {anchorCount}
              {t("propdesigner_anchor_count_suffix")}
            </span>
          )}
          {profile && (
            <span
              className="font-label text-[10px] text-ink-subtle"
              title={`${t("propdesigner_style_profile_updated_prefix")}${new Date((profile.updatedAt as unknown as { seconds: number }).seconds * 1000).toLocaleString()}`}
            >
              v{profile.version}
            </span>
          )}
        </span>
      }
    >
      <p className="text-small leading-relaxed text-ink-muted">{t("propdesigner_style_profile_hint")}</p>

      {/* Anchor images */}
      <ul className="grid grid-cols-3 gap-3 sm:grid-cols-4 lg:grid-cols-6">
        {anchors.map((url, i) => (
          <li key={url} className="group relative aspect-square overflow-hidden rounded-2xl border border-line bg-black/30">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={url} alt={`${t("propdesigner_anchor_alt_prefix")}${i + 1}`} className="h-full w-full object-cover" />
            <button
              type="button"
              onClick={() => removeAnchor(i)}
              aria-label={t("propdesigner_remove_anchor")}
              title={t("propdesigner_remove_anchor")}
              className="absolute right-2 top-2 flex size-7 items-center justify-center rounded-full bg-black/70 text-white opacity-0 backdrop-blur transition-opacity duration-200 hover:bg-status-failed focus-visible:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100"
            >
              <X aria-hidden className="size-3.5" />
            </button>
          </li>
        ))}

        {anchorCount < MAX_ANCHORS && (
          <li>
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={isUploading}
              title={t("propdesigner_add_anchor_image")}
              className="flex aspect-square w-full flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-line-strong text-ink-subtle outline-none transition-colors duration-200 hover:border-brand-strong/60 hover:bg-brand/[0.06] hover:text-brand-strong focus-visible:ring-2 focus-visible:ring-brand-strong/60 disabled:pointer-events-none"
            >
              {isUploading ? (
                <Loader2 aria-hidden className="size-5 animate-spin motion-reduce:animate-none" />
              ) : (
                <>
                  <ImagePlus aria-hidden className="size-5" />
                  <span className="text-xs font-medium">{t("propdesigner_add_short")}</span>
                </>
              )}
            </button>
          </li>
        )}
      </ul>

      <input
        ref={fileInputRef}
        type="file"
        accept="image/png,image/jpeg,image/webp"
        multiple
        className="hidden"
        onChange={handleFileChange}
      />

      {/* Style rules */}
      <Field label={t("propdesigner_style_rules")} hint={t("propdesigner_style_autosave")}>
        <Textarea
          autoGrow
          maxRows={8}
          rows={2}
          value={styleRules}
          onChange={(e) => handleRulesChange(e.target.value)}
          placeholder={t("propdesigner_style_rules_placeholder")}
          className="px-3.5 py-2.5 text-small"
        />
      </Field>

      {error && (
        <p className="rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2 text-xs text-status-failed">{error}</p>
      )}
      {saveState === "error" && (
        <div
          role="status"
          className="flex flex-wrap items-center gap-2 rounded-xl border border-status-failed/30 bg-status-failed/10 px-3 py-2 text-xs text-status-failed"
        >
          <CloudOff aria-hidden className="size-3.5 shrink-0" />
          <span className="min-w-0 flex-1">{t("style_save_failed")}</span>
          <Button size="sm" variant="secondary" onClick={retrySave} data-testid="style-save-retry">
            {t("error_try_again")}
          </Button>
        </div>
      )}
    </Disclosure>
  );
}

function toBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result as string);
    reader.onerror = reject;
    reader.readAsDataURL(file);
  });
}
