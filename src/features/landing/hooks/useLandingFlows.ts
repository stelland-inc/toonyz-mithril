'use client';

import { useRouter } from 'next/navigation';
import { useEffect, useRef, useState, type DragEvent } from 'react';
import { useMithrilAuth } from '@/components/Mithril/auth';
import type { GuidedStyleId } from '@/components/Mithril/Studio/styleConfig';
import type { WorkGenreId } from '@/components/Mithril/config/workGenres';
import { createProject } from '@/components/Mithril/services/firestore';
import { savePipelineSettings } from '@/components/Mithril/services/firestore/pipelineSettings';
import {
  MODEL_OPTIONS,
  QUICKSTART_DURATIONS,
  QUICKSTART_EPISODE_DEFAULT,
  buildQuickstartPipelineSettings,
  buildQuickstartProjectInput,
  isDocxFile,
  parseEpisodeCount,
  quickstartRoute,
  quickstartStagingKey,
  quickstartStagingValue,
  type DisplayAspectRatio,
  type QuickstartDuration,
  type QuickstartModel,
  type UploadType,
} from '../quickstart';
import type { PageT } from './usePageLanguage';

/**
 * State and actions behind the homepage's three overlays — the Trailer/Series
 * intro, the Trailer quick-start form and the inline sign-in/up dialog — ported
 * from the previous homepage with the same behavior:
 *
 * - the intro opens on every load;
 * - submitting the quick-start while signed out opens sign-in and remembers the
 *   submit; once sign-in succeeds, project creation continues automatically;
 * - sign-up always ends in "pending approval" (no auto sign-in, no resume);
 * - nothing can be dismissed while its request is in flight.
 */
export function useLandingFlows(
  t: PageT,
  options: {
    /** In-app navigation (e.g. with a page transition). Defaults to router.push. */
    navigate?: (href: string) => void;
    /** Let the page's opening transition finish before the intro appears. */
    introDelayMs?: number;
  } = {},
) {
  const router = useRouter();
  const navigate = options.navigate ?? ((href: string) => router.push(href));
  const { user, isAuthenticated, login, register } = useMithrilAuth();

  // ── Intro: Trailer vs Series, shown on every load ──────────────────────────
  const [introOpen, setIntroOpen] = useState(false);
  const introDelayMs = options.introDelayMs ?? 0;
  useEffect(() => {
    if (introDelayMs <= 0) {
      setIntroOpen(true);
      return;
    }
    const id = window.setTimeout(() => setIntroOpen(true), introDelayMs);
    return () => window.clearTimeout(id);
    // Runs once per page load, like before.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // ── Quick-start form ──────────────────────────────────────────────────────
  const [quickstartOpen, setQuickstartOpen] = useState(false);
  const [storyText, setStoryText] = useState('');
  const [uploadedFile, setUploadedFile] = useState<File | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [isDragOver, setIsDragOver] = useState(false);
  const [uploadType, setUploadType] = useState<UploadType>('novel');
  const [model, setModel] = useState<QuickstartModel>(MODEL_OPTIONS[0].value);
  const [targetDuration, setTargetDuration] = useState<QuickstartDuration>(QUICKSTART_DURATIONS[0].value);
  const [episodeCount, setEpisodeCount] = useState(QUICKSTART_EPISODE_DEFAULT);
  const [episodeCountInput, setEpisodeCountInput] = useState(String(QUICKSTART_EPISODE_DEFAULT));
  const [aspectRatio, setAspectRatio] = useState<DisplayAspectRatio>('16:9');
  // The work's genre (#920) — required before the trailer project is created.
  const [genre, setGenre] = useState<WorkGenreId | null>(null);
  // Directing style (camera grammar) and visual style pack are different
  // registries that both resolve to project.styleId — only one can be active.
  const [directingStyleId, setDirectingStyleId] = useState<string | undefined>(undefined);
  const [visualStyleId, setVisualStyleId] = useState<GuidedStyleId | undefined>(undefined);
  const [customInstruction, setCustomInstruction] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);

  // ── Inline sign-in / sign-up ──────────────────────────────────────────────
  const [authOpen, setAuthOpen] = useState(false);
  const [authMode, setAuthMode] = useState<'login' | 'register'>('login');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [authError, setAuthError] = useState<string | null>(null);
  const [authSubmitting, setAuthSubmitting] = useState(false);
  const [registerSubmitted, setRegisterSubmitted] = useState(false);
  const pendingSubmitRef = useRef(false);

  function chooseTrailer() {
    setIntroOpen(false);
    setSubmitError(null);
    setQuickstartOpen(true);
  }

  // Series goes straight to the /mithril/video chat (its own source tabs,
  // project creation and auth gate).
  function chooseSeries() {
    setIntroOpen(false);
    navigate('/mithril/video');
  }

  function closeQuickstart() {
    if (!submitting) setQuickstartOpen(false);
  }

  async function selectFile(file: File | null) {
    setUploadedFile(file);
    if (!file) return;
    if (isDocxFile(file)) {
      try {
        const mammoth = await import('mammoth');
        const { value } = await mammoth.extractRawText({ arrayBuffer: await file.arrayBuffer() });
        setStoryText(value);
      } catch (err) {
        console.error('Failed to parse .docx file:', err);
        setSubmitError(t('mithril_home_error_docx_parse'));
      }
      return;
    }
    try {
      setStoryText(await file.text());
    } catch {
      // Unreadable files are left for the user to describe in the textarea.
    }
  }

  function removeFile() {
    setUploadedFile(null);
    setStoryText('');
    if (fileInputRef.current) fileInputRef.current.value = '';
  }

  const dropzone = {
    onDragOver: (e: DragEvent<HTMLElement>) => {
      e.preventDefault();
      setIsDragOver(true);
    },
    onDragLeave: () => setIsDragOver(false),
    onDrop: (e: DragEvent<HTMLElement>) => {
      e.preventDefault();
      setIsDragOver(false);
      const file = e.dataTransfer.files?.[0];
      if (file) void selectFile(file);
    },
  };

  function changeEpisodeCount(raw: string) {
    setEpisodeCountInput(raw);
    const next = parseEpisodeCount(raw);
    if (next !== null) setEpisodeCount(next);
  }

  function commitEpisodeCount() {
    setEpisodeCountInput(String(episodeCount));
  }

  function selectDirectingStyle(id: string | undefined) {
    setDirectingStyleId(id || undefined);
    if (id) setVisualStyleId(undefined);
  }

  function selectVisualStyle(id: GuidedStyleId) {
    setVisualStyleId(id);
    setDirectingStyleId(undefined);
  }

  async function createQuickstartProject() {
    if (!user || !genre) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const projectId = await createProject(
        buildQuickstartProjectInput({ storyText, ownerId: user.id, selectedStyleId: directingStyleId, visualStyleId }),
      );
      await savePipelineSettings(
        projectId,
        buildQuickstartPipelineSettings({ targetDuration, model, aspectRatio, genre, uploadType, episodeCount, customInstruction }),
      );
      // sessionStorage can be full or unavailable — surface that as its own
      // error instead of navigating to a quick-start page with no text.
      try {
        sessionStorage.setItem(quickstartStagingKey(projectId), quickstartStagingValue(storyText, uploadedFile?.name));
      } catch (storageErr) {
        console.error('Failed to stage quickstart text in sessionStorage:', storageErr);
        setSubmitError(t('mithril_home_error_project_create'));
        setSubmitting(false);
        return;
      }
      navigate(quickstartRoute(projectId));
    } catch (err) {
      console.error('Failed to start quick project:', err);
      setSubmitError(t('mithril_home_error_project_create'));
      setSubmitting(false);
    }
  }

  function submitQuickstart() {
    if (!storyText.trim()) {
      setSubmitError(t('mithril_home_error_no_text'));
      return;
    }
    if (!genre) {
      setSubmitError(t('genre_select_required'));
      return;
    }
    if (!isAuthenticated) {
      pendingSubmitRef.current = true;
      setAuthOpen(true);
      return;
    }
    void createQuickstartProject();
  }

  async function submitLogin() {
    if (!email.trim() || !password) {
      setAuthError(t('mithril_home_error_login_fields'));
      return;
    }
    setAuthSubmitting(true);
    setAuthError(null);
    try {
      const result = await login(email.trim(), password);
      if (!result.success) {
        setAuthError(result.error || t('mithril_home_error_login_failed'));
        return;
      }
      setAuthOpen(false);
      setEmail('');
      setPassword('');
    } catch {
      setAuthError(t('mithril_home_error_login_failed'));
    } finally {
      setAuthSubmitting(false);
    }
  }

  async function submitRegister() {
    if (!email.trim() || !password || !displayName.trim()) {
      setAuthError(t('mithril_home_error_register_fields'));
      return;
    }
    if (password.length < 8) {
      setAuthError(t('mithril_home_error_register_password_length'));
      return;
    }
    setAuthSubmitting(true);
    setAuthError(null);
    try {
      const result = await register(email.trim(), password, displayName.trim());
      if (!result.success) {
        setAuthError(result.error || t('mithril_home_error_register_failed'));
        return;
      }
      // Always pending approval — show the confirmation, don't sign in.
      setRegisterSubmitted(true);
    } catch {
      setAuthError(t('mithril_home_error_register_failed'));
    } finally {
      setAuthSubmitting(false);
    }
  }

  function closeAuth() {
    if (authSubmitting) return;
    setAuthOpen(false);
    setAuthMode('login');
    setEmail('');
    setPassword('');
    setDisplayName('');
    setAuthError(null);
    setRegisterSubmitted(false);
  }

  function switchAuthMode(mode: 'login' | 'register') {
    setAuthMode(mode);
    setAuthError(null);
    setRegisterSubmitted(false);
  }

  // Once sign-in succeeds while a quick-start submit was pending, continue it.
  useEffect(() => {
    if (!isAuthenticated) return;
    if (pendingSubmitRef.current) {
      pendingSubmitRef.current = false;
      void createQuickstartProject();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isAuthenticated]);

  return {
    intro: { open: introOpen, dismiss: () => setIntroOpen(false), chooseTrailer, chooseSeries },
    quickstart: {
      open: quickstartOpen,
      close: closeQuickstart,
      storyText,
      setStoryText,
      uploadedFile,
      fileInputRef,
      selectFile,
      removeFile,
      isDragOver,
      dropzone,
      uploadType,
      setUploadType,
      model,
      setModel,
      targetDuration,
      setTargetDuration,
      aspectRatio,
      setAspectRatio,
      genre,
      setGenre,
      episodeCountInput,
      changeEpisodeCount,
      commitEpisodeCount,
      directingStyleId,
      selectDirectingStyle,
      visualStyleId,
      selectVisualStyle,
      customInstruction,
      setCustomInstruction,
      submitting,
      submitError,
      submit: submitQuickstart,
    },
    auth: {
      open: authOpen,
      close: closeAuth,
      mode: authMode,
      switchMode: switchAuthMode,
      email,
      setEmail,
      password,
      setPassword,
      displayName,
      setDisplayName,
      error: authError,
      submitting: authSubmitting,
      registerSubmitted,
      submit: () => void (authMode === 'login' ? submitLogin() : submitRegister()),
    },
  };
}

export type LandingFlows = ReturnType<typeof useLandingFlows>;
