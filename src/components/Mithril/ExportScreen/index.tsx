"use client";

import { useEffect, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { ArrowLeft, Download, Film, Youtube, Instagram, Music2, X as XIcon, MessageCircle, Link2, Check, Loader2 } from "lucide-react";
import { Skeleton } from "@/ui";
import { getMetadata } from "@/components/Mithril/services/firestore";
import { useToast } from "@/hooks/use-toast";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";

interface ExportScreenProps {
  projectId: string;
}

interface ShareTarget {
  key: string;
  label: string;
  icon: React.ReactNode;
  /** Opens a real platform share/upload flow when one exists. */
  onClick: () => void;
}

/**
 * Completion screen shown once a project has a real merged video file (not the
 * client-side "sequenced clips" preview). Reached from:
 *  - WebnovelTrailer's "Merge (real)" action (video-gen stage)
 *  - WebnovelTrailerTimelineReview's "Export" action (timeline stage)
 * Both persist `finalVideoUrl` on the project doc before navigating here, so
 * reloading/revisiting this URL always reflects the latest export.
 *
 * Share buttons are honest about what each platform actually allows from a web
 * page: only X has a real "open composer with this link" intent. None of the
 * others accept a video file via a URL — YouTube/Instagram/TikTok uploads need
 * their own app or an authenticated upload flow, and KakaoTalk needs the Kakao
 * JS SDK (not wired up here). Those fall back to "copy the link, paste it
 * yourself" rather than pretending to post on the user's behalf.
 */
export default function ExportScreen({ projectId }: ExportScreenProps) {
  const { toast } = useToast();
  const { t } = useLanguage();
  const [projectName, setProjectName] = useState<string>("");
  const [finalVideoUrl, setFinalVideoUrl] = useState<string | null | undefined>(undefined);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void getMetadata(projectId)
      .then((meta) => {
        if (cancelled) return;
        setProjectName(meta?.name || "");
        setFinalVideoUrl(meta?.finalVideoUrl ?? null);
      })
      .catch(() => {
        if (cancelled) return;
        setFinalVideoUrl(null);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  const shareUrl = finalVideoUrl || "";

  function copyLink(successMessage: string) {
    if (!shareUrl) return;
    navigator.clipboard
      .writeText(shareUrl)
      .then(() => {
        setCopied(true);
        toast({ title: t("export_link_copied_title"), description: successMessage });
        setTimeout(() => setCopied(false), 2000);
      })
      .catch(() => {
        toast({ variant: "destructive", title: t("export_copy_failed_title"), description: t("export_copy_failed_desc") });
      });
  }

  const shareTargets: ShareTarget[] = [
    {
      key: "x",
      label: "X",
      icon: <XIcon size={20} />,
      onClick: () => {
        const text = projectName
          ? interpolate(t("export_share_text_with_name"), { name: projectName })
          : t("export_share_text_default");
        window.open(
          `https://twitter.com/intent/tweet?text=${encodeURIComponent(text)}&url=${encodeURIComponent(shareUrl)}`,
          "_blank",
          "noopener,noreferrer"
        );
      },
    },
    {
      key: "youtube",
      label: "YouTube",
      icon: <Youtube size={20} />,
      onClick: () => copyLink(t("export_share_youtube_hint")),
    },
    {
      key: "instagram",
      label: "Instagram",
      icon: <Instagram size={20} />,
      onClick: () => copyLink(t("export_share_instagram_hint")),
    },
    {
      key: "tiktok",
      label: "TikTok",
      icon: <Music2 size={20} />,
      onClick: () => copyLink(t("export_share_tiktok_hint")),
    },
    {
      key: "kakao",
      label: t("export_share_kakao_label"),
      icon: <MessageCircle size={20} />,
      onClick: () => copyLink(t("export_share_kakao_hint")),
    },
    {
      key: "copy",
      label: copied ? t("export_copied_label") : t("export_copy_link_label"),
      icon: copied ? <Check size={20} /> : <Link2 size={20} />,
      onClick: () => copyLink(t("export_share_generic_hint")),
    },
  ];

  return (
    <div className="relative min-h-[100svh] bg-canvas font-ui text-ink">
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-[620px] bg-[radial-gradient(70%_60%_at_50%_0%,rgb(var(--m-brand-deep)/0.32),transparent_70%)]" />

      <header className="sticky top-0 z-20 border-b border-line bg-canvas/80 backdrop-blur-xl">
        <div className="mx-auto flex h-16 max-w-5xl items-center gap-3 px-4 sm:px-8">
          <Link
            href="/projects"
            className="group inline-flex h-9 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-small text-ink-muted outline-none transition-colors hover:bg-white/[0.06] hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/70"
          >
            <ArrowLeft size={16} className="transition-transform duration-200 group-hover:-translate-x-0.5" aria-hidden />
            {t("export_back_to_project")}
          </Link>
          <span aria-hidden className="h-5 w-px bg-line-strong" />
          <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
        </div>
      </header>

      <main className="relative mx-auto max-w-5xl px-4 pb-20 pt-8 sm:px-8 sm:pt-12">
        {finalVideoUrl === undefined && (
          <div role="status" aria-label={t("mithril_loading")}>
            <Skeleton className="h-3 w-32 rounded-md" />
            <Skeleton className="mt-4 h-10 w-2/3 rounded-lg" />
            <div className="relative mt-8 flex aspect-video w-full items-center justify-center overflow-hidden rounded-2xl border border-line bg-surface">
              <Skeleton className="absolute inset-0 rounded-none" />
              <Loader2 className="relative animate-spin text-ink-subtle" size={28} aria-hidden />
            </div>
          </div>
        )}

        {finalVideoUrl === null && (
          <div className="relative flex flex-col items-center overflow-hidden rounded-3xl border border-line bg-surface/40 px-6 py-20 text-center">
            <div aria-hidden className="pointer-events-none absolute inset-0 bg-[radial-gradient(50%_60%_at_50%_0%,rgb(var(--m-brand)/0.14),transparent)]" />
            <span aria-hidden className="relative mb-6 flex size-16 items-center justify-center rounded-2xl border border-brand-strong/30 bg-surface-raised text-brand-strong shadow-[0_20px_40px_-20px_rgb(var(--m-brand)/0.8)]">
              <Film size={28} />
            </span>
            <p className="relative font-display text-[1.75rem] font-medium leading-tight text-ink">{t("export_no_video_title")}</p>
            <p className="relative mt-3 max-w-md text-body text-ink-muted">{t("export_no_video_desc")}</p>
            <Link
              href="/projects"
              className="relative mt-7 inline-flex h-10 items-center gap-2 rounded-full border border-line-strong bg-white/[0.03] px-5 text-body font-medium text-ink outline-none transition-colors hover:border-brand-strong/50 hover:bg-brand-soft focus-visible:ring-2 focus-visible:ring-brand-strong/70"
            >
              <ArrowLeft size={16} aria-hidden />
              {t("export_back_to_project")}
            </Link>
          </div>
        )}

        {finalVideoUrl && (
          <>
            <p className="flex items-center gap-2 font-label text-[11px] uppercase tracking-[0.24em] text-brand-strong">
              <span aria-hidden className="size-1.5 rounded-full bg-status-completed shadow-[0_0_10px_rgb(var(--m-status-completed))]" />
              {t("mithril_projects_hero_finished")}
            </p>
            <h1 className="mt-3 text-balance font-display text-[clamp(2rem,4.5vw,3.5rem)] font-medium leading-[1.04] tracking-[-0.02em] text-ink">
              {projectName || t("export_title_fallback")}
            </h1>
            <p className="mt-3 text-body text-ink-muted">{t("export_ready_desc")}</p>

            {/* The screen: the video with a soft glow of the brand behind it */}
            <div className="relative mt-8">
              <div aria-hidden className="absolute -inset-6 rounded-[2rem] bg-[radial-gradient(60%_60%_at_50%_50%,rgb(var(--m-brand)/0.28),transparent_70%)] blur-2xl" />
              <div className="relative aspect-video w-full overflow-hidden rounded-2xl border border-white/10 bg-black shadow-[0_40px_90px_-30px_rgb(0_0_0/0.95)]">
                <video src={finalVideoUrl} controls playsInline className="h-full w-full object-contain" />
              </div>
            </div>

            <div className="mt-8 flex flex-col gap-6 sm:flex-row sm:items-start sm:justify-between">
              <a
                href={finalVideoUrl}
                download
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex h-12 shrink-0 items-center justify-center gap-2 rounded-full bg-brand-gradient px-7 text-body-lg font-semibold text-white shadow-glow outline-none transition-[filter,box-shadow] hover:brightness-110 hover:shadow-glow-lg focus-visible:ring-2 focus-visible:ring-brand-strong/80"
              >
                <Download size={18} aria-hidden />
                {t("export_download_button")}
              </a>

              <div className="min-w-0">
                <p className="mb-3 text-small font-medium text-ink-muted">{t("export_share_section_title")}</p>
                <div className="no-scrollbar -mx-1 flex items-start gap-2 overflow-x-auto px-1 pb-1">
                  {shareTargets.map((target) => (
                    <button
                      key={target.key}
                      type="button"
                      onClick={target.onClick}
                      className="group flex w-16 shrink-0 flex-col items-center gap-1.5 rounded-xl py-1 outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70"
                    >
                      <span className="flex size-12 items-center justify-center rounded-full border border-line-strong bg-white/[0.03] text-ink-muted transition-[background-color,border-color,color,transform] duration-200 group-hover:-translate-y-0.5 group-hover:border-brand-strong/50 group-hover:bg-brand/15 group-hover:text-ink">
                        {target.icon}
                      </span>
                      <span className="w-full truncate text-center text-[11px] text-ink-subtle transition-colors group-hover:text-ink-muted">{target.label}</span>
                    </button>
                  ))}
                </div>
              </div>
            </div>
            <p className="mt-6 max-w-2xl text-small leading-relaxed text-ink-subtle">{t("export_share_disclaimer")}</p>
          </>
        )}
      </main>
    </div>
  );
}
