"use client";

import Link from "next/link";
import Image from "next/image";
import { MithrilAuthGate, useMithrilAuth } from "@/components/Mithril/auth";
import QuickstartChatBox from "@/components/Mithril/QuickstartChatBox";
import SideNav from "@/components/Mithril/SideNav";
import { useLanguage } from "@/contexts/LanguageContext";

export default function VideoQuickstartPage() {
  const { t, language, setLanguageOverride } = useLanguage();
  const { isAuthenticated, user } = useMithrilAuth();

  return (
    <MithrilAuthGate>
      {/* Same logo+badge / EN-KO toggle / sign-in bar as the homepage header,
          kept to this page's own height so SideNav's top-16 offset lines up. */}
      <header className="fixed top-0 left-0 right-0 z-50 h-16 bg-[#080808]/90 backdrop-blur-md border-b border-white/[0.08]">
        <div className="pl-3 pr-6 md:pl-5 md:pr-10 h-16 flex items-center justify-between">
          <Link href="/" className="flex items-center gap-2.5 hover:opacity-80 transition-opacity">
            <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
            <span className="text-[11px] font-medium tracking-[0.18em] text-[#619CD1] border border-[#619CD140] px-1.5 py-0.5 rounded uppercase">{t("mithril_home_studio_badge")}</span>
          </Link>

          <div className="flex items-center gap-3">
            <div className="flex items-center rounded-full border border-white/[0.14] p-0.5 text-[12px] font-medium">
              {(["en", "ko"] as const).map((lang) => (
                <button
                  key={lang}
                  onClick={() => setLanguageOverride(lang)}
                  aria-pressed={language === lang}
                  className={`px-2.5 py-1 rounded-full transition-colors duration-150 ${
                    language === lang ? "bg-[#619CD1] text-white" : "text-[#7A7672] hover:text-white"
                  }`}
                >
                  {lang === "en" ? "EN" : "KO"}
                </button>
              ))}
            </div>

            {isAuthenticated && user ? (
              <Link
                href="/mithril"
                title={user.displayName || user.email}
                className="w-9 h-9 rounded-full bg-[#619CD1]/20 text-[#619CD1] flex items-center justify-center text-sm font-bold uppercase hover:bg-[#619CD1]/30 transition-colors flex-shrink-0"
              >
                {(user.displayName || user.email || "?").charAt(0)}
              </Link>
            ) : (
              <Link
                href="/mithril"
                className="text-[15px] font-semibold px-4 py-2 rounded-lg bg-[#619CD1] hover:bg-[#4A85BA] text-white transition-all duration-200 hover:shadow-[0_0_20px_rgba(97,156,209,0.4)]"
              >
                {t("mithril_home_nav_sign_in")}
              </Link>
            )}
          </div>
        </div>
      </header>

      <SideNav t={t} />

      <div className="min-h-screen bg-black flex flex-col items-center justify-center px-6 pt-16 md:pl-[230px]">
        <QuickstartChatBox />
      </div>
    </MithrilAuthGate>
  );
}
