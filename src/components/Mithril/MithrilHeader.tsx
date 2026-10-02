"use client";

import { useState, useEffect, useMemo } from "react";
import Link from "next/link";
import Image from "next/image";
import { usePathname, useSearchParams } from "next/navigation";
import { FolderOpen, Shield, Globe, LogOut, Pencil } from "lucide-react";
import { useMithrilAuth } from "@/components/Mithril/auth";
import { useLanguage } from "@/contexts/LanguageContext";
import { useProject } from "@/contexts/ProjectContext";
import { phrase, langPairList } from "@/utils/phrases";
import type { Language } from "@/components/Types";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/shadcnUI/Dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/shadcnUI/DropdownMenu";
import { Button } from "@/components/shadcnUI/Button";
import { Switch } from "@/components/shadcnUI/Switch";
import { useUiMode } from "@/components/Mithril/hooks/useUiMode";
import type { UiMode } from "@/components/Mithril/config/projectTypes";
import { listProjects } from "@/components/Mithril/services/firestore";
import type { ProjectMetadata } from "@/components/Mithril/services/firestore";
import { TYPE_CATEGORY_MAP, CATEGORY_CONFIG } from "@/components/Mithril/ProjectListPage";
import type { TypeCategory } from "@/components/Mithril/ProjectListPage";
import RenameProjectModal from "@/components/Mithril/RenameProjectModal";

export default function MithrilHeader() {
  const { user, logout, isAuthenticated, isAdmin } = useMithrilAuth();
  const { language, dictionary, setLanguageOverride } = useLanguage();
  const { currentProject, setCurrentProject } = useProject();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const [openLanguageDialog, setOpenLanguageDialog] = useState(false);
  const [projects, setProjects] = useState<ProjectMetadata[]>([]);
  const [projectsLoading, setProjectsLoading] = useState(false);
  const [isRenameModalOpen, setIsRenameModalOpen] = useState(false);

  // UI mode toggle. MithrilHeader is rendered both inside and outside
  // MithrilProvider, so we use the provider-independent localStorage bridge
  // (useUiMode) which stays in sync with MithrilContext via a window event.
  const { uiMode, setUiMode } = useUiMode();
  const handleUiModeChange = (checked: boolean) => {
    const next: UiMode = checked ? "expert" : "simple";
    setUiMode(next);
    // Best-effort Firestore write-through (matches MithrilContext behaviour).
    void fetch("/api/mithril/user/preferences", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ uiMode: next }),
    }).catch(() => {
      // ignore — localStorage already persisted the change
    });
  };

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

  const handleLanguageChange = (lang: Language) => {
    setLanguageOverride(lang);
    setOpenLanguageDialog(false);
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

  return (
    <>
      <header className="fixed top-0 left-0 right-0 h-14 z-20
                         bg-black/90 backdrop-blur-xl
                         border-b border-white/[0.08]
                         flex items-center justify-between px-4">
        <div className="flex items-center gap-1">
          <Link href="/" className="flex items-center hover:opacity-80 transition-opacity">
            <Image
              src="/mithril.png"
              alt="Mithril"
              width={96}
              height={24}
              className="h-4 w-auto"
              priority
            />
          </Link>
          <DropdownMenu onOpenChange={handleProjectsDropdownOpen}>
            <DropdownMenuTrigger asChild>
              <Button
                variant="ghost"
                title={phrase(dictionary, "sidebar_projects", language) || "Projects"}
                className={`h-auto w-auto ml-1 p-2 rounded-lg transition-colors ${
                  pathname === '/projects' || pathname === '/'
                    ? "text-[#619CD1] bg-[#619CD1]/10 hover:bg-[#619CD1]/10"
                    : "text-white/50 hover:text-white hover:bg-white/[0.06]"
                }`}
              >
                <FolderOpen size={18} />
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="w-56 bg-[#141416] border-white/[0.1] text-white/80">
              <DropdownMenuItem asChild>
                <Link href="/projects" className="cursor-pointer w-full">
                  ← All Projects
                </Link>
              </DropdownMenuItem>
              <DropdownMenuSeparator className="bg-white/[0.08]" />
              {projectsLoading ? (
                <DropdownMenuItem disabled>Loading...</DropdownMenuItem>
              ) : uniqueCategories.length === 0 ? (
                <DropdownMenuItem disabled>No projects</DropdownMenuItem>
              ) : (
                uniqueCategories.map((cat) => (
                  <DropdownMenuItem key={cat} asChild>
                    <Link href={`/projects?category=${cat}`} className="cursor-pointer w-full">
                      {CATEGORY_CONFIG[cat].label}
                    </Link>
                  </DropdownMenuItem>
                ))
              )}
            </DropdownMenuContent>
          </DropdownMenu>
          {currentProject?.name && pathname.startsWith('/mithril') && (
            <Button
              variant="ghost"
              onClick={() => setIsRenameModalOpen(true)}
              title="Rename project"
              className="h-auto group gap-1.5 ml-1 px-2 py-1 rounded-lg text-white/70 hover:text-white hover:bg-white/[0.06] transition-colors min-w-0"
            >
              <span className="text-sm font-medium truncate max-w-[240px] hidden sm:block">
                {currentProject.name}
              </span>
              <Pencil size={13} className="opacity-0 group-hover:opacity-60 transition-opacity flex-shrink-0 hidden sm:block" />
            </Button>
          )}
        </div>
        {/* Centre slot: the stage stepper (StageRail) portals into this on wide screens. Empty on
            pages without a stepper. */}
        <div
          id="mithril-header-stage-rail"
          className="hidden xl:flex absolute left-1/2 top-0 h-full -translate-x-1/2 items-center justify-center pointer-events-none"
        />
        <div className="flex items-center gap-1">
          {isAuthenticated && user && (
            <div
              className="hidden sm:flex mr-2 w-7 h-7 rounded-full bg-[#619CD1]/20 text-[#619CD1] items-center justify-center text-xs font-bold uppercase flex-shrink-0"
              title={user.displayName || user.email}
            >
              {(user.displayName || user.email || "?").charAt(0)}
            </div>
          )}
          {isAuthenticated && (
            <label
              className="flex items-center gap-1.5 mr-1 px-1.5 py-1 rounded-lg cursor-pointer select-none text-white/50 hover:text-white transition-colors"
              title="Toggle Expert mode"
            >
              <span className="text-xs font-medium hidden sm:block">Expert mode</span>
              <Switch
                checked={uiMode === "expert"}
                onCheckedChange={handleUiModeChange}
                aria-label="Expert mode"
              />
            </label>
          )}
          <Button
            variant="ghost"
            onClick={() => setOpenLanguageDialog(true)}
            title={phrase(dictionary, "language", language) || "Language"}
            className="h-auto w-auto p-2 rounded-lg text-white/50 hover:text-white hover:bg-white/[0.06] transition-colors"
          >
            <Globe size={18} />
          </Button>
          {isAdmin && (
            <Link
              href="/mithril/admin"
              title={phrase(dictionary, "sidebar_admin", language) || "Admin"}
              className={`p-2 rounded-lg transition-colors ${
                pathname.startsWith('/mithril/admin')
                  ? "text-[#619CD1] bg-[#619CD1]/10"
                  : "text-white/50 hover:text-white hover:bg-white/[0.06]"
              }`}
            >
              <Shield size={18} />
            </Link>
          )}
          {isAuthenticated && (
            <Button
              variant="ghost"
              onClick={() => logout()}
              title={phrase(dictionary, "logout", language) || "Logout"}
              className="h-auto w-auto p-2 rounded-lg text-white/50 hover:text-white hover:bg-white/[0.06] transition-colors"
            >
              <LogOut size={18} />
            </Button>
          )}
        </div>
      </header>

      <Dialog open={openLanguageDialog} onOpenChange={setOpenLanguageDialog}>
        <DialogContent className="sm:max-w-[425px]">
          <DialogHeader>
            <DialogTitle>{phrase(dictionary, "language", language) || "Language"}</DialogTitle>
          </DialogHeader>
          <div className="grid gap-2 py-4">
            {langPairList.map((langPair) => (
              <Button
                key={langPair.code}
                variant={language === langPair.code ? "default" : "outline"}
                className="w-full justify-start"
                onClick={() => handleLanguageChange(langPair.code as Language)}
              >
                {langPair.name}
              </Button>
            ))}
          </div>
        </DialogContent>
      </Dialog>

      <RenameProjectModal
        open={isRenameModalOpen}
        onOpenChange={setIsRenameModalOpen}
        project={currentProject}
        onProjectRenamed={handleProjectRenamed}
      />
    </>
  );
}
