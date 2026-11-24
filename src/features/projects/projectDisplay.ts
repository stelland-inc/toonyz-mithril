import {
  BookOpenText,
  Clapperboard,
  Film,
  ImagePlay,
  PanelsTopLeft,
  ScrollText,
  Wand2,
  type LucideIcon,
} from 'lucide-react';
import type { Language } from '@/components/Types';
import type { TypeCategory } from '@/components/Mithril/ProjectListPage';
import { getStageConfig, type ProjectType } from '@/components/Mithril/config/projectTypes';
import type { ProjectMetadata } from '@/components/Mithril/services/firestore';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';

/**
 * How each project type category looks in the new UI: its label, icon and the
 * colours of the artwork shown while a project has no thumbnail. Colours are
 * RGB channels (like the --m-* tokens).
 */
export const CATEGORY_UI: Record<TypeCategory, { labelKey: TranslationKey; icon: LucideIcon; art: [string, string] }> = {
  'novel-to-video': { labelKey: 'mithril_projects_category_novel', icon: BookOpenText, art: ['124 92 255', '67 56 202'] },
  'manga-to-video': { labelKey: 'mithril_projects_category_manga', icon: ImagePlay, art: ['192 38 211', '109 40 217'] },
  'webtoon-to-video': { labelKey: 'mithril_projects_category_webtoon', icon: PanelsTopLeft, art: ['56 130 246', '79 70 229'] },
  'webnovel-trailer': { labelKey: 'mithril_projects_category_trailer', icon: Clapperboard, art: ['244 114 82', '190 24 93'] },
  'manga-to-webtoon': { labelKey: 'mithril_projects_category_manga_webtoon', icon: ScrollText, art: ['244 63 94', '147 51 234'] },
  'video-to-video': { labelKey: 'mithril_projects_category_v2v', icon: Film, art: ['245 158 11', '220 38 38'] },
  'ip-to-video': { labelKey: 'mithril_projects_category_ip', icon: Wand2, art: ['20 184 166', '37 99 235'] },
};

/** A project counts as completed once it has a merged final video (trailer / novel types). */
export const isCompleted = (project: Pick<ProjectMetadata, 'finalVideoUrl'>) => Boolean(project.finalVideoUrl);

/** Firestore Timestamp, Date, ISO string or millis → Date (null when absent or invalid). */
export function toDate(value: unknown): Date | null {
  if (!value) return null;
  if (typeof (value as { toDate?: unknown }).toDate === 'function') return (value as { toDate: () => Date }).toDate();
  const date = new Date(value as string | number | Date);
  return Number.isNaN(date.getTime()) ? null : date;
}

const localeOf = (language: Language) => (language === 'en' ? 'en-US' : 'ko-KR');

export function formatDate(date: Date | null, language: Language): string {
  if (!date) return '';
  return new Intl.DateTimeFormat(localeOf(language), { year: 'numeric', month: 'short', day: 'numeric' }).format(date);
}

export function formatDateTime(date: Date | null, language: Language): string {
  if (!date) return '';
  return new Intl.DateTimeFormat(localeOf(language), { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

/** "3 hours ago" for the last week, then the date. */
export function formatRelative(date: Date | null, language: Language, now = Date.now()): string {
  if (!date) return '';
  const seconds = (date.getTime() - now) / 1000;
  const abs = Math.abs(seconds);
  const rtf = new Intl.RelativeTimeFormat(localeOf(language), { numeric: 'auto' });
  if (abs < 45) return rtf.format(0, 'second');
  if (abs < 3600) return rtf.format(Math.round(seconds / 60), 'minute');
  if (abs < 86_400) return rtf.format(Math.round(seconds / 3600), 'hour');
  if (abs < 86_400 * 7) return rtf.format(Math.round(seconds / 86_400), 'day');
  return formatDate(date, language);
}

/** The stage's own translated name; "Step n" when the type has no such stage. */
export function stageLabel(projectType: ProjectType, stageId: number | undefined, language: Language): string {
  const id = stageId || 1;
  const config = getStageConfig(projectType, id);
  const label = config ? translate(config.labelKey as TranslationKey, language) : '';
  return label || interpolate(translate('mithril_projects_stage_n', language), { n: id });
}
