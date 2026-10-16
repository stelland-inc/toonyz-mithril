"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AtSign, ChevronDown, Copy, ImagePlus, Loader2, Sparkles, Trash2, X } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { Button } from "@/components/shadcnUI/Button";
import { Textarea } from "@/components/shadcnUI/Textarea";
import type { PropDocument } from "../services/firestore/types";
import type { IpVideoClipDocument } from "../services/firestore/ipVideoClips";
import { uploadStoryboardImage } from "../services/s3/images";
import type { getProviderOptions } from "../VideoGenerator/providers";
import {
  MAX_REFERENCE_IMAGES,
  MENTION_STOP_LOOKAHEAD,
  MULTI_REFERENCE_PROVIDERS,
  buildClipSubmission,
  characterImage,
  IMAGE_TAG_SOURCE,
  escapeRegExp,
  referenceImageTag,
  visibleEntry,
  type IpProviderId,
} from "./ipVideoUtils";

interface Props {
  clip: IpVideoClipDocument;
  index: number;
  projectId: string;
  characters: PropDocument[];
  providerOptions: ReturnType<typeof getProviderOptions>;
  canDelete: boolean;
  onChange: (patch: Partial<IpVideoClipDocument>) => void;
  onGenerate: () => void;
  onDuplicate: () => void;
  onDelete: () => void;
}

const dot: Record<string, string> = {
  completed: "bg-emerald-400",
  failed: "bg-red-400",
  pending: "bg-amber-400 animate-pulse",
  generating: "bg-amber-400 animate-pulse",
};

/** Reads a File as raw base64 (no `data:` prefix), which is what the image upload API takes. */
function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result).split(",", 2)[1] ?? "");
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
}

export default function IpVideoClipCard({
  clip,
  index,
  projectId,
  characters,
  providerOptions,
  canDelete,
  onChange,
  onGenerate,
  onDuplicate,
  onDelete,
}: Props) {
  const { t } = useLanguage();
  const tr = (key: string) => (t as unknown as (k: string) => string)(key);

  const entry = visibleEntry(clip);
  const latest = clip.history[clip.history.length - 1];
  const busy = latest?.status === "pending" || latest?.status === "generating";
  const provider = providerOptions.find((p) => p.id === clip.providerId) ?? providerOptions[0];
  const submission = useMemo(() => buildClipSubmission(clip, characters), [clip, characters]);

  // ── @-mention autocomplete (same behaviour as before, now per card) ──
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const overlayRef = useRef<HTMLDivElement | null>(null);
  const [mentionQuery, setMentionQuery] = useState<string | null>(null);
  const [mentionStart, setMentionStart] = useState<number | null>(null);
  const imageLabel = tr("ipv_image_tag");
  // Everything the prompt can @-mention: the project's characters and this clip's reference images.
  type MentionItem = { key: string; label: string; image?: string };
  const mentionItems = useMemo<MentionItem[]>(
    () => [
      ...characters.map((c) => ({ key: c.id, label: c.name, image: characterImage(c) })),
      ...clip.referenceImageUrls.map((url, i) => ({ key: `img-${i}`, label: `${imageLabel}${i + 1}`, image: url })),
    ],
    [characters, clip.referenceImageUrls, imageLabel]
  );
  const mentionMatches = useMemo(() => {
    if (mentionQuery === null) return [];
    const q = mentionQuery.toLowerCase();
    return mentionItems.filter((m) => m.label.toLowerCase().includes(q)).slice(0, 8);
  }, [mentionQuery, mentionItems]);

  const highlightPattern = useMemo(() => {
    const names = characters.map((c) => c.name).filter(Boolean);
    const parts = [
      ...(names.length ? [`@(?:${names.map(escapeRegExp).join("|")})${MENTION_STOP_LOOKAHEAD}`] : []),
      ...(clip.referenceImageUrls.length ? [IMAGE_TAG_SOURCE] : []),
    ];
    if (parts.length === 0) return null;
    return new RegExp(`(${parts.join("|")})`, "gi");
  }, [characters, clip.referenceImageUrls.length]);
  const segments = useMemo(
    () => (highlightPattern ? clip.prompt.split(highlightPattern) : [clip.prompt]),
    [clip.prompt, highlightPattern]
  );

  function handlePromptChange(e: React.ChangeEvent<HTMLTextAreaElement>) {
    const value = e.target.value;
    onChange({ prompt: value });
    if (value.trim()) setRefError(null);
    const cursor = e.target.selectionStart ?? value.length;
    const match = /@([\w가-힣]*)$/.exec(value.slice(0, cursor));
    setMentionQuery(match ? match[1] : null);
    setMentionStart(match ? cursor - match[0].length : null);
  }

  function insertMention(label: string) {
    if (mentionStart === null) return;
    const cursor = textareaRef.current?.selectionStart ?? clip.prompt.length;
    const before = clip.prompt.slice(0, mentionStart);
    onChange({ prompt: `${before}@${label} ${clip.prompt.slice(cursor)}` });
    setMentionQuery(null);
    setMentionStart(null);
    requestAnimationFrame(() => {
      const pos = before.length + label.length + 2;
      textareaRef.current?.setSelectionRange(pos, pos);
      textareaRef.current?.focus();
    });
  }

  // Clicking a reference image's thumbnail writes its tag into the prompt at the cursor.
  function insertImageTag(position: number) {
    const tag = referenceImageTag(position, imageLabel);
    const el = textareaRef.current;
    const start = el?.selectionStart ?? clip.prompt.length;
    const end = el?.selectionEnd ?? start;
    const before = clip.prompt.slice(0, start);
    const spacer = before && !/\s$/.test(before) ? " " : "";
    onChange({ prompt: `${before}${spacer}${tag} ${clip.prompt.slice(end)}` });
    requestAnimationFrame(() => {
      const pos = before.length + spacer.length + tag.length + 1;
      el?.focus();
      el?.setSelectionRange(pos, pos);
    });
  }

  // ── character dropdown ──
  const [pickerOpen, setPickerOpen] = useState(false);
  const pickerRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!pickerOpen) return;
    const close = (e: MouseEvent) => {
      if (!pickerRef.current?.contains(e.target as Node)) setPickerOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [pickerOpen]);

  // The length shows as a compact "길이 5s" box; clicking it opens the slider.
  const [lengthOpen, setLengthOpen] = useState(false);
  const lengthBoxRef = useRef<HTMLDivElement | null>(null);
  useEffect(() => {
    if (!lengthOpen) return;
    const close = (e: MouseEvent) => {
      if (!lengthBoxRef.current?.contains(e.target as Node)) setLengthOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [lengthOpen]);

  const toggleCharacter = (id: string) =>
    onChange({
      characterIds: clip.characterIds.includes(id) ? clip.characterIds.filter((c) => c !== id) : [...clip.characterIds, id],
    });

  // ── reference images ──
  const [uploading, setUploading] = useState(false);
  const [refError, setRefError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const room = MAX_REFERENCE_IMAGES - submission.referenceImageUrls.length;

  async function addReferenceFromBase64(base64: string, mime: string) {
    const url = await uploadStoryboardImage(projectId, 9000 + clip.seq, Date.now() % 1_000_000, base64, mime);
    return url;
  }

  async function handleFiles(files: FileList | null) {
    if (!files || files.length === 0) return;
    setUploading(true);
    setRefError(null);
    try {
      const urls: string[] = [];
      for (const file of Array.from(files).slice(0, Math.max(0, room))) {
        urls.push(await addReferenceFromBase64(await fileToBase64(file), file.type || "image/png"));
      }
      if (urls.length) onChange({ referenceImageUrls: [...clip.referenceImageUrls, ...urls] });
    } catch {
      setRefError(tr("ipv_upload_failed"));
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  }

  async function handleGenerateReference() {
    if (uploading || room <= 0) return;
    if (!clip.prompt.trim()) {
      setRefError(tr("ipv_need_prompt"));
      textareaRef.current?.focus();
      return;
    }
    setUploading(true);
    setRefError(null);
    try {
      const res = await fetch("/api/generate_prop_sheet/generate-image", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: clip.prompt.trim(), aspectRatio: clip.aspectRatio }),
      });
      const data = (await res.json()) as { error?: string; imageBase64?: string };
      if (!res.ok || !data.imageBase64) throw new Error(data?.error || "Image generation failed.");
      const url = await addReferenceFromBase64(data.imageBase64, "image/jpeg");
      onChange({ referenceImageUrls: [...clip.referenceImageUrls, url] });
    } catch (err) {
      setRefError(err instanceof Error ? err.message : tr("ipv_upload_failed"));
    } finally {
      setUploading(false);
    }
  }

  const pickedCharacters = clip.characterIds
    .map((id) => characters.find((c) => c.id === id))
    .filter((c): c is PropDocument => !!c);
  const usesOnlyFirst = !MULTI_REFERENCE_PROVIDERS.includes(clip.providerId) && submission.referenceImageUrls.length > 1;
  const aspectCss = clip.aspectRatio === "16:9" ? "16 / 9" : "9 / 16";

  return (
    <section
      id={`ip-video-${clip.id}`}
      className="flex flex-col gap-4 rounded-2xl border border-white/[0.14] bg-[#0E0E0E]/90 p-4 shadow-[0_20px_60px_rgba(0,0,0,0.45)] md:flex-row"
    >
      {/* Left: the video + its history */}
      <div className="flex w-full flex-col gap-2 md:w-[46%] md:shrink-0">
        <div className="relative w-full overflow-hidden rounded-xl border border-white/[0.08] bg-black/40" style={{ aspectRatio: aspectCss, maxHeight: 420 }}>
          {entry?.status === "completed" && entry.videoUrl ? (
            <video key={entry.jobId} src={entry.videoUrl} controls loop className="h-full w-full object-contain" />
          ) : (
            <div className="flex h-full w-full flex-col items-center justify-center gap-2 text-[13px] text-white/40">
              {entry && (entry.status === "pending" || entry.status === "generating") ? (
                <>
                  <Loader2 className="h-5 w-5 animate-spin" />
                  {tr(entry.status === "pending" ? "mithril_ip_status_pending" : "mithril_ip_status_generating")}
                </>
              ) : entry?.status === "failed" ? (
                <span className="px-4 text-center">{entry.error || tr("mithril_ip_status_failed")}</span>
              ) : (
                tr("mithril_ip_status_idle")
              )}
            </div>
          )}
        </div>

        {clip.history.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] text-white/40">{tr("ipv_history")}</span>
            {clip.history.map((h, i) => (
              <button
                key={h.jobId}
                type="button"
                onClick={() => onChange({ selectedJobId: h.jobId })}
                title={h.prompt}
                className={`flex items-center gap-1.5 rounded-md border px-2 py-1 text-[11px] transition-colors ${
                  entry?.jobId === h.jobId
                    ? "border-[#619CD1]/60 bg-[#619CD1]/15 text-white"
                    : "border-white/[0.14] text-white/60 hover:text-white"
                }`}
              >
                <span className={`h-1.5 w-1.5 rounded-full ${dot[h.status] ?? "bg-white/30"}`} />#{i + 1}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Right: prompt, characters, references, settings */}
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-[15px] font-semibold text-white">
            {tr("ipv_video_title")} {index + 1}
          </h3>
          <div className="flex items-center gap-1">
            <button type="button" onClick={onDuplicate} title={tr("ipv_duplicate")} aria-label={tr("ipv_duplicate")} className="flex h-8 w-8 items-center justify-center rounded-md text-white/50 hover:bg-white/10 hover:text-white">
              <Copy size={15} />
            </button>
            <button
              type="button"
              onClick={onDelete}
              disabled={!canDelete}
              title={tr("ipv_delete")}
              aria-label={tr("ipv_delete")}
              className="flex h-8 w-8 items-center justify-center rounded-md text-white/50 hover:bg-red-500/20 hover:text-white disabled:cursor-not-allowed disabled:opacity-30"
            >
              <Trash2 size={15} />
            </button>
          </div>
        </div>

        {/* Characters: dropdown + chips */}
        <div className="flex flex-wrap items-center gap-2">
          <div ref={pickerRef} className="relative">
            <button
              type="button"
              onClick={() => setPickerOpen((open) => !open)}
              aria-expanded={pickerOpen}
              className="flex items-center gap-1.5 rounded-lg border border-white/[0.14] bg-[#161616] px-3 py-1.5 text-[13px] text-white/80 hover:text-white"
            >
              <AtSign size={13} className="text-[#8DB9E3]" />
              {tr("ipv_pick_character")}
              <ChevronDown size={13} className={`transition-transform ${pickerOpen ? "rotate-180" : ""}`} />
            </button>
            {pickerOpen && (
              <div className="absolute left-0 top-full z-30 mt-1 max-h-64 w-64 overflow-y-auto rounded-lg border border-white/[0.14] bg-[#161616] p-1 shadow-xl">
                {characters.length === 0 ? (
                  <p className="px-3 py-2 text-[12px] text-white/40">{tr("ipv_no_characters")}</p>
                ) : (
                  characters.map((c) => {
                    const img = characterImage(c);
                    const picked = clip.characterIds.includes(c.id);
                    return (
                      <button
                        key={c.id}
                        type="button"
                        onClick={() => toggleCharacter(c.id)}
                        className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-[13px] text-white/80 hover:bg-white/10"
                      >
                        <span className="flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-md bg-black/40">
                          {img ? (
                            // eslint-disable-next-line @next/next/no-img-element
                            <img src={img} alt="" className="h-full w-full object-cover" />
                          ) : (
                            <AtSign size={12} className="text-white/30" />
                          )}
                        </span>
                        <span className="min-w-0 flex-1 truncate">{c.name}</span>
                        <span className={`h-4 w-4 rounded border ${picked ? "border-[#619CD1] bg-[#619CD1]" : "border-white/30"}`} />
                      </button>
                    );
                  })
                )}
              </div>
            )}
          </div>
          {pickedCharacters.map((c) => (
            <span key={c.id} className="flex items-center gap-1.5 rounded-full border border-[rgba(143,171,212,0.3)] bg-[rgba(143,171,212,0.1)] py-1 pl-1 pr-2 text-[11px] text-white/80">
              <span className="flex h-5 w-5 items-center justify-center overflow-hidden rounded-full bg-black/40">
                {characterImage(c) ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={characterImage(c)} alt="" className="h-full w-full object-cover" />
                ) : (
                  <AtSign size={9} className="text-white/30" />
                )}
              </span>
              <span className="max-w-[100px] truncate">{c.name}</span>
              <button type="button" onClick={() => toggleCharacter(c.id)} aria-label="remove" className="text-white/40 hover:text-white">
                <X size={11} />
              </button>
            </span>
          ))}
        </div>

        {/* Prompt with @ highlight */}
        <div className="relative">
          <div
            ref={overlayRef}
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 select-none overflow-hidden whitespace-pre-wrap break-words rounded-md border border-transparent px-3 py-2 text-base !text-[15px] text-transparent md:text-sm"
          >
            {segments.map((seg, i) =>
              i % 2 === 1 ? (
                <span key={i} className="rounded-[3px] bg-[rgba(143,171,212,0.35)] [box-shadow:0_0_0_3px_rgba(143,171,212,0.35)]">
                  {seg}
                </span>
              ) : (
                <span key={i}>{seg}</span>
              )
            )}
            {"​"}
          </div>
          <Textarea
            ref={textareaRef}
            value={clip.prompt}
            onChange={handlePromptChange}
            onScroll={(e) => {
              if (overlayRef.current) overlayRef.current.scrollTop = e.currentTarget.scrollTop;
            }}
            placeholder={tr("mithril_home_ip_prompt_placeholder")}
            rows={5}
            disabled={busy}
            className="relative resize-none border-white/[0.14] bg-transparent !text-[15px] text-white placeholder:text-white/30"
          />
          {mentionMatches.length > 0 && (
            <div className="absolute left-0 right-0 top-full z-20 mt-1 overflow-hidden rounded-lg border border-white/[0.14] bg-[#161616] shadow-lg">
              {mentionMatches.map((m) => (
                <button
                  key={m.key}
                  type="button"
                  onMouseDown={(e) => {
                    e.preventDefault();
                    insertMention(m.label);
                  }}
                  className="flex min-h-[40px] w-full items-center gap-2 px-3 py-2 text-left text-[13px] text-white/80 hover:bg-white/10"
                >
                  {m.image ? (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img src={m.image} alt="" className="h-6 w-6 shrink-0 rounded object-cover" />
                  ) : (
                    <AtSign size={12} className="text-[#8FABD4]" />
                  )}
                  {m.label}
                </button>
              ))}
            </div>
          )}
          {mentionItems.length > 0 && mentionMatches.length === 0 && (
            <p className="mt-1.5 text-[11px] text-white/30">{tr("mithril_ip_mention_hint")}</p>
          )}
        </div>

        {/* Reference images: sheets of the used characters + uploads */}
        <div className="flex flex-col gap-1.5">
          <div className="flex flex-wrap items-center gap-2">
            {submission.characters.map((c) => characterImage(c) && (
              <span key={`sheet-${c.id}`} title={c.name} className="h-11 w-11 overflow-hidden rounded-md border border-[#619CD1]/50 bg-black/40">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={characterImage(c)} alt={c.name} className="h-full w-full object-cover" />
              </span>
            ))}
            {clip.referenceImageUrls.map((url, i) => (
              <span key={url} className="group relative h-11 w-11 overflow-hidden rounded-md border border-white/[0.14] bg-black/40">
                <button
                  type="button"
                  onClick={() => insertImageTag(i + 1)}
                  title={`@${imageLabel}${i + 1}`}
                  className="h-full w-full"
                >
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={url} alt="" className="h-full w-full object-cover" />
                </button>
                <span className="pointer-events-none absolute inset-x-0 bottom-0 bg-black/70 text-center text-[9px] leading-tight text-[#8FABD4]">
                  @{imageLabel}{i + 1}
                </span>
                <button
                  type="button"
                  onClick={() => onChange({ referenceImageUrls: clip.referenceImageUrls.filter((u) => u !== url) })}
                  aria-label="remove reference"
                  className="absolute right-0 top-0 hidden rounded-bl bg-black/70 p-0.5 text-white hover:bg-red-600 group-hover:block"
                >
                  <X size={10} />
                </button>
              </span>
            ))}
            <input ref={fileInputRef} type="file" accept="image/*" multiple className="hidden" onChange={(e) => void handleFiles(e.target.files)} />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={uploading || room <= 0 || busy}
              title={room <= 0 ? tr("ipv_ref_full") : busy ? tr("ipv_busy_hint") : undefined}
              className="flex h-11 items-center gap-1.5 rounded-md border border-dashed border-white/25 px-3 text-[12px] text-white/70 hover:border-white/50 hover:text-white disabled:opacity-40"
            >
              {uploading ? <Loader2 size={14} className="animate-spin" /> : <ImagePlus size={14} />}
              {tr("ipv_add_reference")}
            </button>
            <button
              type="button"
              onClick={() => void handleGenerateReference()}
              disabled={uploading || room <= 0 || busy}
              title={room <= 0 ? tr("ipv_ref_full") : busy ? tr("ipv_busy_hint") : undefined}
              className="flex h-11 items-center gap-1.5 rounded-md border border-white/[0.14] px-3 text-[12px] text-white/70 hover:text-white disabled:opacity-40"
            >
              <Sparkles size={14} />
              {tr("ipv_generate_reference")}
            </button>
          </div>
          {usesOnlyFirst && <p className="text-[11px] text-amber-300/80">{tr("ipv_first_only_hint")}</p>}
          {refError && <p className="text-[12px] text-red-400">{refError}</p>}
        </div>

        {/* Settings + generate */}
        <div className="flex flex-wrap items-center gap-3">
          <select
            value={clip.providerId}
            onChange={(e) => {
              const next = providerOptions.find((p) => p.id === e.target.value);
              onChange({
                providerId: e.target.value,
                duration: next?.constraints.durations.includes(clip.duration ?? -1) ? clip.duration : (next?.constraints.durations[0] ?? 5),
              });
            }}
            disabled={busy}
            className="rounded-lg border border-white/[0.14] bg-[#161616] px-3 py-1.5 text-[13px] text-white/80 disabled:opacity-40"
          >
            {providerOptions.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
          {(() => {
            const lengths = provider?.constraints.durations ?? [];
            if (lengths.length === 0) return null;
            const found = lengths.indexOf(clip.duration ?? -1);
            const index = found >= 0 ? found : 0;
            return (
              <div ref={lengthBoxRef} className="relative">
                <button
                  type="button"
                  onClick={() => setLengthOpen((v) => !v)}
                  disabled={busy}
                  aria-expanded={lengthOpen}
                  aria-label={tr("ipv_length")}
                  className="flex items-center gap-2 rounded-lg border border-white/[0.14] bg-[#161616] px-3 py-1.5 text-[13px] text-white/80 transition-colors hover:border-[#619CD1]/60 disabled:opacity-40"
                >
                  <span className="text-white/50">{tr("ipv_length")}</span>
                  <span className="tabular-nums text-white">{lengths[index]}s</span>
                  <ChevronDown className={`h-3.5 w-3.5 text-white/50 transition-transform ${lengthOpen ? "rotate-180" : ""}`} />
                </button>
                {lengthOpen && (
                  <div className="absolute left-0 top-full z-20 mt-1 flex items-center gap-2 rounded-lg border border-white/[0.14] bg-[#161616] px-3 py-2 shadow-xl">
                    <input
                      type="range"
                      min={0}
                      max={lengths.length - 1}
                      step={1}
                      value={index}
                      disabled={busy || lengths.length < 2}
                      onChange={(e) => onChange({ duration: lengths[Number(e.target.value)] })}
                      aria-label={tr("ipv_length")}
                      className="h-1.5 w-32 cursor-pointer accent-[#619CD1] disabled:opacity-40"
                    />
                    <span className="w-9 text-right text-[13px] tabular-nums text-white">{lengths[index]}s</span>
                  </div>
                )}
              </div>
            );
          })()}
          <select
            value={clip.aspectRatio}
            onChange={(e) => onChange({ aspectRatio: e.target.value as "16:9" | "9:16" })}
            disabled={busy}
            aria-label={tr("ipv_aspect_ratio")}
            className="rounded-lg border border-white/[0.14] bg-[#161616] px-3 py-1.5 text-[13px] text-white/80 disabled:opacity-40"
          >
            {(provider?.constraints.aspectRatios ?? []).map((ar) => (
              <option key={ar.value} value={ar.value}>
                {ar.label}
              </option>
            ))}
          </select>
          <Button
            onClick={onGenerate}
            disabled={busy || !clip.prompt.trim()}
            className="ml-auto h-auto rounded-full bg-[#4A70A9] px-5 py-2 text-[13px] font-semibold text-white hover:bg-[#3A5A87] disabled:opacity-40"
          >
            {busy && <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />}
            {clip.history.length > 0 ? tr("mithril_ip_regenerate") : tr("mithril_ip_generate")}
          </Button>
        </div>
      </div>
    </section>
  );
}

export type { IpProviderId };
