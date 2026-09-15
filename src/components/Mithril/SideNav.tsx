"use client";

import Link from "next/link";
import { Instrument_Sans } from "next/font/google";
import type { Translate, TranslationKey } from "@/lib/i18n";

const dmSans = Instrument_Sans({ subsets: ["latin"], weight: ["400", "500", "600", "700"] });

type SideNavIcon = "book" | "image" | "layers" | "play" | "video" | "folder";

// Novel/Manga/Webtoon → Video collapse into one "Video Generation" entry that
// goes to the quickstart chat box instead of a category's project list.
const ASIDE_NAV_ITEMS: { labelKey: TranslationKey; href: string; icon: SideNavIcon }[] = [
  { labelKey: "mithril_home_side_my_projects", href: "/projects", icon: "folder" },
  { labelKey: "mithril_home_side_video_gen", href: "/mithril/video", icon: "video" },
  { labelKey: "mithril_home_side_trailer", href: "/mithril/new-project?category=webnovel-trailer", icon: "play" },
];

function SideNavIconSvg({ icon }: { icon: SideNavIcon }) {
  return (
    <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" className="flex-shrink-0">
      {icon === "book" && <>
        <path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20" />
        <path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z" />
      </>}
      {icon === "image" && <>
        <rect x="3" y="3" width="18" height="18" rx="2" ry="2" />
        <circle cx="8.5" cy="8.5" r="1.5" />
        <polyline points="21 15 16 10 5 21" />
      </>}
      {icon === "layers" && <>
        <polygon points="12 2 2 7 12 12 22 7 12 2" />
        <polyline points="2 17 12 22 22 17" />
        <polyline points="2 12 12 17 22 12" />
      </>}
      {icon === "play" && <polygon points="5 3 19 12 5 21 5 3" />}
      {icon === "video" && <>
        <polygon points="23 7 16 12 23 17 23 7" />
        <rect x="1" y="5" width="15" height="14" rx="2" ry="2" />
      </>}
      {icon === "folder" && (
        <path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2Z" />
      )}
    </svg>
  );
}

/** Shared with the homepage's own sidebar — takes `t` as a prop rather than
 *  reading useLanguage() itself, since the homepage drives its EN/KO toggle
 *  from page-local state instead of the global language context. */
export default function SideNav({ t }: { t: Translate }) {
  return (
    <aside className="fixed left-0 top-16 bottom-0 z-40 hidden md:flex md:flex-col w-[230px] bg-[#0A0A0A]/70 backdrop-blur-md border-r border-white/[0.08] px-4 py-6">
      <nav className="flex flex-col gap-1.5">
        {ASIDE_NAV_ITEMS.map((item) => (
          <Link
            key={item.labelKey}
            href={item.href}
            className="flex items-center gap-3.5 px-3.5 py-3 rounded-lg text-[#9A9490] hover:text-white hover:bg-white/[0.05] transition-colors duration-200"
          >
            <SideNavIconSvg icon={item.icon} />
            <span className={`${dmSans.className} text-[14px] font-medium`}>{t(item.labelKey)}</span>
          </Link>
        ))}
      </nav>
    </aside>
  );
}
