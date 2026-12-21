"use client";

import { useState, useEffect, useMemo } from "react";
import Link from "next/link";
import Image from "next/image";
import { usePathname, useSearchParams } from "next/navigation";
import { ArrowLeft, ChevronDown, FolderKanban, Pencil, Shield } from "lucide-react";
import { useMithrilAuth } from "@/components/Mithril/auth";
import { useLanguage } from "@/contexts/LanguageContext";
import { useProject } from "@/contexts/ProjectContext";
import { langPairList } from "@/utils/phrases";
import type { Language } from "@/components/Types";
import { listProjects } from "@/components/Mithril/services/firestore";
import type { ProjectMetadata } from "@/components/Mithril/services/firestore";
import { TYPE_CATEGORY_MAP } from "@/components/Mithril/ProjectListPage";
import type { TypeCategory } from "@/components/Mithril/ProjectListPage";
import RenameProjectModal from "@/components/Mithril/RenameProjectModal";
import {
  Menu,
  MenuCheckboxItem,
  MenuContent,
  MenuItem,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuSeparator,
  MenuTrigger,
  cn,
} from "@/ui";
import { AccountMenu } from "@/features/app/AccountMenu";
import { ExpertSwitch } from "@/features/app/ExpertSwitch";
import { useExpertMode, useMediaQuery } from "@/features/app/hooks";
import { CATEGORY_UI } from "@/features/projects/projectDisplay";

/**
 * Top bar of the studio (and of the other pages that still use it: credits, admin).
 * Back to the projects (menu with every type that has projects), the open project's
 * name (opens Project settings), the centre slot the StageRail portals into on wide
 * screens, Expert mode, Admin, and the account menu (language, sign out).
 */
export default function MithrilHeader() {
  const { user, isAuthenticated, isAdmin } = useMithrilAuth();
  const { language, t, setLanguageOverride } = useLanguage();
  const { currentProject, setCurrentProject } = useProject();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [projects, setProjects] = useState<ProjectMetadata[]>([]);
  const [projectsLoading, setProjectsLoading] = useState(false);
  const [isRenameModalOpen, setIsRenameModalOpen] = useState(false);
  const wide = useMediaQuery("(min-width: 768px)");

  // UI mode toggle. MithrilHeader is rendered both inside and outside
  // MithrilProvider, so it uses the provider-independent localStorage bridge
  // (useUiMode, via useExpertMode) which stays in sync with MithrilContext via a
  // window event, plus a best-effort write of { uiMode } to the preferences.
  const { expert, setExpert } = useExpertMode();

  const uniqueCategories = useMemo(() => {
    const seen = new Set<TypeCategory>();
    projects.forEach((p) => {
      const cat = TYPE_CATEGORY_MAP[p.projectType];
      if (cat) seen.add(cat);
    });
    return Array.from(seen);
  }, [projects]);

  useEffect(() => {
    if (currentProject?.name && pathname.startsWith('/mithril')) {
      document.title = `${currentProject.name} | Mithril`;
    } else {
      document.title = 'Mithril';
    }
  }, [currentProject?.name, pathname, searchParams]);

  const handleLanguageChange = (lang: string) => {
    setLanguageOverride(lang as Language);
  };

  function handleProjectRenamed(updated: ProjectMetadata) {
    setCurrentProject(updated);
    setIsRenameModalOpen(false);
  }

  async function handleProjectsDropdownOpen(open: boolean) {
    if (!open || !user) return;
    setProjectsLoading(true);
    try {
      const data = await listProjects({ id: user.id, role: user.role });
      setProjects(data);
    } catch {
      // ignore
    } finally {
      setProjectsLoading(false);
    }
  }

  const onProjectsPage = pathname === '/projects' || pathname === '/';
  const onAdmin = pathname.startsWith('/mithril/admin');
  const uiLanguage = language === 'en' ? 'en' : 'ko';

  return (
    <>
      <header
        className="fixed top-0 left-0 right-0 h-16 z-20 flex items-center justify-between gap-3 px-3 sm:px-4
                   border-b border-line bg-canvas/80 font-ui text-ink backdrop-blur-xl
                   shadow-[inset_0_-1px_0_rgb(var(--m-brand)/0.08)]"
      >
        <div className="flex min-w-0 items-center gap-1.5">
          <Link
            href="/"
            className="mr-1 flex shrink-0 items-center rounded-md outline-none transition-opacity hover:opacity-80 focus-visible:ring-2 focus-visible:ring-brand-strong/70"
          >
            <Image src="/mithril.png" alt="Mithril" width={96} height={24} className="h-4 w-auto" priority />
          </Link>
          <span aria-hidden className="mx-1 hidden h-5 w-px bg-line-strong sm:block" />

          <Menu modal={false} onOpenChange={handleProjectsDropdownOpen}>
            <MenuTrigger
              aria-label={t('mithril_header_projects_menu')}
              className={cn(
                "group flex h-9 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-small font-medium outline-none transition-colors duration-200",
                "focus-visible:ring-2 focus-visible:ring-brand-strong/70",
                onProjectsPage
                  ? "bg-brand/[0.14] text-brand-strong"
                  : "text-ink-muted hover:bg-white/[0.06] hover:text-ink data-[state=open]:bg-white/[0.08] data-[state=open]:text-ink",
              )}
            >
              <FolderKanban className="size-[18px]" aria-hidden />
              <span className="hidden 2xl:inline">{t('mithril_app_nav_projects')}</span>
              <ChevronDown className="size-3.5 opacity-60 transition-transform duration-200 group-data-[state=open]:rotate-180" aria-hidden />
            </MenuTrigger>
            <MenuContent align="start" className="w-64">
              <MenuItem asChild>
                <Link href="/projects">
                  <ArrowLeft />
                  {t('mithril_header_all_projects')}
                </Link>
              </MenuItem>
              <MenuSeparator />
              <MenuLabel>{t('mithril_header_by_type')}</MenuLabel>
              {projectsLoading ? (
                <MenuItem disabled>{t('mithril_header_loading')}</MenuItem>
              ) : uniqueCategories.length === 0 ? (
                <MenuItem disabled>{t('mithril_header_no_projects')}</MenuItem>
              ) : (
                uniqueCategories.map((cat) => {
                  const Icon = CATEGORY_UI[cat].icon;
                  return (
                    <MenuItem key={cat} asChild>
                      <Link href={`/projects?category=${cat}`}>
                        <Icon />
                        {t(CATEGORY_UI[cat].labelKey)}
                      </Link>
                    </MenuItem>
                  );
                })
              )}
            </MenuContent>
          </Menu>

          {currentProject?.name && pathname.startsWith('/mithril') && (
            <>
              <span aria-hidden className="text-ink-subtle">/</span>
              <button
                type="button"
                onClick={() => setIsRenameModalOpen(true)}
                aria-label={`${currentProject.name} — ${t('mithril_header_rename')}`}
                title={t('mithril_header_rename')}
                className="group flex h-9 min-w-0 items-center gap-2 rounded-full px-2.5 text-small font-semibold text-ink outline-none transition-colors duration-200 hover:bg-white/[0.06] focus-visible:ring-2 focus-visible:ring-brand-strong/70"
              >
                <span className="max-w-[120px] truncate sm:max-w-[240px]">{currentProject.name}</span>
                <Pencil className="size-3.5 shrink-0 text-ink-subtle opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100" aria-hidden />
              </button>
            </>
          )}
        </div>

        {/* Centre slot: the stage stepper (StageRail) portals into this on wide screens. Empty on
            pages without a stepper. A flex item between the two sides (not absolutely centred),
            so a long project name and the rail can never overlap. */}
        <div
          id="mithril-header-stage-rail"
          className="hidden xl:flex min-w-0 flex-1 h-full items-center justify-center overflow-hidden pointer-events-none"
        />

        <div className="flex shrink-0 items-center gap-2">
          {/* Previous / Next of the open step, once its own title row has scrolled away (StageRail fills it). */}
          <div id="mithril-header-stage-nav" className="hidden md:block" />
          {/* Gives its place to that pair while the page is scrolled (html[data-studio-stuck]). */}
          <div className="hidden transition-[grid-template-columns,opacity,visibility] duration-300 ease-out-expo motion-reduce:transition-none md:grid md:grid-cols-[1fr] [html[data-studio-stuck]_&]:invisible [html[data-studio-stuck]_&]:grid-cols-[0fr] [html[data-studio-stuck]_&]:opacity-0">
          <div className="-my-2 flex min-w-0 items-center gap-2 overflow-hidden py-2 [&>*]:shrink-0">
          {isAuthenticated && (
            <ExpertSwitch checked={expert} onChange={setExpert} label={t('mithril_app_expert_mode')} className="inline-flex" />
          )}
          {isAdmin && (
            <Link
              href="/mithril/admin"
              aria-label={t('mithril_app_nav_admin')}
              title={t('mithril_app_nav_admin')}
              aria-current={onAdmin ? 'page' : undefined}
              className={cn(
                "flex size-9 items-center justify-center rounded-full outline-none transition-colors duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/70",
                onAdmin ? "bg-brand/[0.14] text-brand-strong" : "text-ink-muted hover:bg-white/[0.06] hover:text-ink",
              )}
            >
              <Shield className="size-[18px]" aria-hidden />
            </Link>
          )}
          </div>
          </div>
          <AccountMenu labels={{ menu: t('mithril_home_account_menu'), signedInAs: t('mithril_home_signed_in_as'), logout: t('logout') }}>
            {!wide && (
              <MenuCheckboxItem checked={expert} onCheckedChange={setExpert} onSelect={(e) => e.preventDefault()}>
                <span className="block text-ink">{t('mithril_app_expert_mode')}</span>
                <span className="block text-small text-ink-subtle">{t('mithril_app_expert_mode_hint')}</span>
              </MenuCheckboxItem>
            )}
            <MenuLabel>{t('language')}</MenuLabel>
            <MenuRadioGroup value={uiLanguage} onValueChange={handleLanguageChange}>
              {langPairList.map((pair) => (
                <MenuRadioItem key={pair.code} value={pair.code} onSelect={(e) => e.preventDefault()}>
                  {pair.name}
                </MenuRadioItem>
              ))}
            </MenuRadioGroup>
          </AccountMenu>
        </div>
      </header>

      <RenameProjectModal
        open={isRenameModalOpen}
        onOpenChange={setIsRenameModalOpen}
        project={currentProject}
        onProjectRenamed={handleProjectRenamed}
      />
    </>
  );
}
