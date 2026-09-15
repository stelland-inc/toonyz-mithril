"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Download, Youtube, Instagram, Music2, X as XIcon, MessageCircle, Link2, Check, Loader2 } from "lucide-react";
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
    <div className="min-h-screen bg-[#0a0a0a] text-white">
      <div className="border-b border-white/10 px-6 py-4">
        <div className="max-w-2xl mx-auto flex items-center gap-3">
          <Link href="/projects" className="text-white/40 hover:text-white/70 text-sm transition-colors">
            {t("export_back_to_project")}
          </Link>
          <span className="text-white/20">/</span>
          <h1 className="text-sm font-medium text-white truncate">{projectName || t("export_title_fallback")}</h1>
        </div>
      </div>

      <div className="max-w-2xl mx-auto px-6 py-10">
        {finalVideoUrl === undefined && (
          <div className="flex flex-col items-center justify-center gap-3 py-24 text-white/40">
            <Loader2 className="animate-spin" size={24} />
            <p className="text-sm">{t("mithril_loading")}</p>
          </div>
        )}

        {finalVideoUrl === null && (
          <div className="flex flex-col items-center justify-center gap-3 py-24 text-center">
            <p className="text-[15px] font-semibold text-white">{t("export_no_video_title")}</p>
            <p className="text-[13px] text-white/40">{t("export_no_video_desc")}</p>
          </div>
        )}

        {finalVideoUrl && (
          <>
            <p className="text-[13px] text-white/40 text-center mb-4">{t("export_ready_desc")}</p>

            <div className="relative aspect-video w-full overflow-hidden rounded-xl border border-white/10 bg-black shadow-[0_20px_60px_rgba(0,0,0,0.5)]">
              <video src={finalVideoUrl} controls playsInline className="h-full w-full object-contain" />
            </div>

            <a
              href={finalVideoUrl}
              download
              target="_blank"
              rel="noopener noreferrer"
              className="mt-6 flex w-full items-center justify-center gap-2 rounded-xl bg-[#619CD1] hover:bg-[#4A85BA] py-3.5 text-[15px] font-semibold text-white transition-colors"
            >
              <Download size={18} />
              {t("export_download_button")}
            </a>

            <div className="mt-8">
              <p className="text-[12px] text-white/40 mb-3">{t("export_share_section_title")}</p>
              <div className="flex items-center gap-3 overflow-x-auto pb-1">
                {shareTargets.map((target) => (
                  <button
                    key={target.key}
                    type="button"
                    onClick={target.onClick}
                    className="flex flex-col items-center gap-1.5 shrink-0 w-16 group"
                  >
                    <span className="flex items-center justify-center w-12 h-12 rounded-full border border-white/[0.14] bg-white/[0.03] text-white/70 group-hover:text-white group-hover:border-white/30 transition-colors">
                      {target.icon}
                    </span>
                    <span className="text-[11px] text-white/50 group-hover:text-white/80 transition-colors truncate w-full text-center">
                      {target.label}
                    </span>
                  </button>
                ))}
              </div>
              <p className="mt-3 text-[11px] text-white/25 leading-relaxed">
                {t("export_share_disclaimer")}
              </p>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
