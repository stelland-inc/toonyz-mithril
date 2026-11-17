"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { useLanguage } from "@/contexts/LanguageContext";
import type { StyleProfile } from "../services/firestore/types";
import { Button } from "@/features/studio/StudioButton";
import { Card } from "@/components/shadcnUI/Card";
import { Textarea } from "@/components/shadcnUI/Textarea";

interface StyleProfilePanelProps {
  projectId: string;
  profile: StyleProfile | null;
  onSave: (anchors: string[], styleRules: string) => Promise<void>;
}

const MAX_ANCHORS = 4;

export default function StyleProfilePanel({
  projectId,
  profile,
  onSave,
}: StyleProfilePanelProps) {
  const { t } = useLanguage();
  const [isOpen, setIsOpen] = useState(false);
  const [anchors, setAnchors] = useState<string[]>(profile?.anchors ?? []);
  const [styleRules, setStyleRules] = useState(profile?.styleRules ?? "");
  const [isSaving, setIsSaving] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const debounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Sync when profile prop changes (e.g. after initial load)
  useEffect(() => {
    setAnchors(profile?.anchors ?? []);
    setStyleRules(profile?.styleRules ?? "");
  }, [profile]);

  const save = useCallback(
    async (nextAnchors: string[], nextRules: string) => {
      setIsSaving(true);
      setError(null);
      try {
        await onSave(nextAnchors, nextRules);
      } catch (e) {
        setError(e instanceof Error ? e.message : t("propdesigner_save_failed"));
      } finally {
        setIsSaving(false);
      }
    },
    [onSave, t]
  );

  const handleRulesChange = (value: string) => {
    setStyleRules(value);
    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => save(anchors, value), 500);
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
      setError(e instanceof Error ? e.message : t("propdesigner_upload_failed"));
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
    <Card className="bg-surface-overlay/60 border-line-strong rounded-lg overflow-hidden">
      {/* Header — always visible */}
      <Button
        variant="ghost"
        onClick={() => setIsOpen((v) => !v)}
        className="w-full h-auto flex items-center justify-between px-4 py-3 text-left hover:bg-surface-overlay/40 rounded-lg"
      >
        <div className="flex items-center gap-2">
          <svg
            xmlns="http://www.w3.org/2000/svg"
            className="w-4 h-4 text-pink-400"
            fill="none"
            viewBox="0 0 24 24"
            strokeWidth={1.5}
            stroke="currentColor"
          >
            <path
              strokeLinecap="round"
              strokeLinejoin="round"
              d="M9.53 16.122a3 3 0 0 0-5.78 1.128 2.25 2.25 0 0 1-2.4 2.245 4.5 4.5 0 0 0 8.4-2.245c0-.399-.078-.78-.22-1.128Zm0 0a15.998 15.998 0 0 0 3.388-1.62m-5.043-.025a15.994 15.994 0 0 1 1.622-3.395m3.42 3.42a15.995 15.995 0 0 0 4.764-4.648l3.876-5.814a1.151 1.151 0 0 0-1.597-1.597L14.146 6.32a15.996 15.996 0 0 0-4.649 4.763m3.42 3.42a6.776 6.776 0 0 0-3.42-3.42"
            />
          </svg>
          <span className="text-sm font-bold text-ink-subtle">{t("propdesigner_style_profile")}</span>
          {anchorCount > 0 && (
            <span className="text-[10px] px-1.5 py-0.5 bg-pink-900/50 text-pink-300 border border-pink-700/50 rounded font-bold">
              {anchorCount}{t("propdesigner_anchor_count_suffix")}
            </span>
          )}
          {profile && (
            <span
              className="text-[10px] text-ink-subtle font-mono"
              title={`${t("propdesigner_style_profile_updated_prefix")}${new Date((profile.updatedAt as unknown as { seconds: number }).seconds * 1000).toLocaleString()}`}
            >
              v{profile.version}
            </span>
          )}
          {isSaving && (
            <span className="text-[10px] text-ink-subtle animate-pulse">{t("propdesigner_saving")}</span>
          )}
        </div>
        <svg
          xmlns="http://www.w3.org/2000/svg"
          className={`w-4 h-4 text-ink-subtle transition-transform ${isOpen ? "rotate-180" : ""}`}
          fill="none"
          viewBox="0 0 24 24"
          strokeWidth={2}
          stroke="currentColor"
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="m19 9-7 7-7-7" />
        </svg>
      </Button>

      {/* Expanded content */}
      {isOpen && (
        <div className="px-4 pb-4 space-y-4 border-t border-line-strong">
          <p className="text-xs text-ink-subtle pt-3">
            {t("propdesigner_style_profile_hint")}
          </p>

          {/* Anchor thumbnails */}
          <div className="flex flex-wrap gap-2">
            {anchors.map((url, i) => (
              <div key={url} className="relative group w-16 h-16">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={url}
                  alt={`${t("propdesigner_anchor_alt_prefix")}${i + 1}`}
                  className="w-16 h-16 object-cover rounded border border-line-strong"
                />
                <Button
                  variant="destructive"
                  size="icon"
                  onClick={() => removeAnchor(i)}
                  className="absolute -top-1.5 -right-1.5 w-4 h-4 h-auto rounded-full text-[10px] leading-none hidden group-hover:flex items-center justify-center p-0"
                  title={t("propdesigner_remove_anchor")}
                >
                  ×
                </Button>
              </div>
            ))}

            {anchorCount < MAX_ANCHORS && (
              <Button
                variant="outline"
                onClick={() => fileInputRef.current?.click()}
                disabled={isUploading}
                className="w-16 h-16 h-auto border-2 border-dashed border-line-strong hover:border-brand-strong/50 bg-transparent rounded flex flex-col items-center justify-center gap-1 text-ink-subtle hover:text-brand-strong hover:bg-transparent"
                title={t("propdesigner_add_anchor_image")}
              >
                {isUploading ? (
                  <svg className="w-5 h-5 animate-spin" fill="none" viewBox="0 0 24 24">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8v8z" />
                  </svg>
                ) : (
                  <>
                    <svg xmlns="http://www.w3.org/2000/svg" className="w-5 h-5" fill="none" viewBox="0 0 24 24" strokeWidth={1.5} stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" d="M12 4.5v15m7.5-7.5h-15" />
                    </svg>
                    <span className="text-[9px] font-bold">{t("propdesigner_add_short")}</span>
                  </>
                )}
              </Button>
            )}
          </div>

          <input
            ref={fileInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            multiple
            className="hidden"
            onChange={handleFileChange}
          />

          {/* Style rules */}
          <div className="space-y-1">
            <label className="text-xs font-bold text-ink-subtle">{t("propdesigner_style_rules")}</label>
            <Textarea
              value={styleRules}
              onChange={(e) => handleRulesChange(e.target.value)}
              placeholder={t("propdesigner_style_rules_placeholder")}
              rows={2}
              className="w-full bg-surface-overlay border-line-strong rounded !text-sm text-ink-subtle placeholder-ink-subtle focus-visible:ring-pink-500 resize-none"
            />
          </div>

          {error && (
            <p className="text-xs text-status-failed">{error}</p>
          )}
        </div>
      )}
    </Card>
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
