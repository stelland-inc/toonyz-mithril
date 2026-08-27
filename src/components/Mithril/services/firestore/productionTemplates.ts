import {
  collection,
  doc,
  getDoc,
  getDocs,
  setDoc,
} from 'firebase/firestore';
import { db } from '@/lib/firestore';
import type { TranslationKey } from '@/lib/i18n';

/**
 * Production template service.
 *
 * Reads/writes `production_templates/{genre}` — the genre-level episode
 * skeletons that drive storyboard generation. Documents are seeded by the
 * backend builder script (`scripts/build_templates.py`); this service lets PDs
 * tune them without a redeploy. The backend `get_production_template` reads the
 * doc fresh on every generation, so a saved edit takes effect on the next run.
 *
 * The doc shape mirrors the backend Pydantic models (`ProductionTemplate` /
 * `TemplateSlot` in `app/models/job.py`). Keep the two in sync.
 */

const COLLECTION = 'production_templates';

export interface TemplateSlot {
  order: number;
  structure_slot: string;
  mg_id: string;
  hook_id: string;
  target_hook_strength: number;
  shot_type: string;
  angle: string;
  movement: string;
  technique: string;
  color_hex: string;
  notes: string;
}

export interface ProductionTemplate {
  genre: string;
  version: number;
  updatedBy: string;
  slots: TemplateSlot[];
}

// ---------------------------------------------------------------------------
// Taxonomy (mirrors app/services/datasets/taxonomy.py)
// ---------------------------------------------------------------------------
// MG/hook dropdowns are populated from these tables so PDs can only pick valid
// IDs. Keep keys + Korean labels in sync with the backend taxonomy.
//
// The Korean below is NOT UI copy and must not be localized: it is a verbatim
// mirror of the backend table, whose strings are injected into the story
// adaptation prompt (`app/prompts/story_adaptation.py`). Translating them would
// desync the two tables and change model input. Only `mg_scene_type` is ever
// rendered, and the editor renders it through `MG_SCENE_LABEL_KEYS` instead of
// reading the field — see ProductionTemplateEditor.tsx.

export interface MGEntry {
  mg_scene_type: string;
  mg_direction: string;
}

export interface HookEntry {
  hook_type_en: string;
  hook_definition: string;
}

/* eslint-disable mithril/no-raw-hangul -- backend prompt data mirror, not UI copy (see note above). */
export const MG_TAXONOMY: Record<string, MGEntry> = {
  MG_I01: { mg_scene_type: '감정선 컷 (표정)', mg_direction: 'ECU 정지화면 → 천천히 줌인 또는 팬' },
  MG_I02: { mg_scene_type: '액션선(집중선)', mg_direction: '카메라 셰이크 + 모션블러' },
  MG_I03: { mg_scene_type: '말풍선 대사', mg_direction: '캐릭터 컷 → 반응컷 교차' },
  MG_I04: { mg_scene_type: '침묵 컷(무대사)', mg_direction: '3~5s 슬로우줌 정지화면' },
  MG_I05: { mg_scene_type: '다중분할 컷', mg_direction: '순차 컷 편집 or PIP 분할화면' },
  MG_I06: { mg_scene_type: '배경 전환 컷', mg_direction: '슬라이드/와이프 전환' },
  MG_I07: { mg_scene_type: '크기변화 컷(원근)', mg_direction: '달리줌 or 점프컷' },
  MG_I08: { mg_scene_type: '효과음 텍스트', mg_direction: 'SFX + 화면효과 동기화' },
  MG_N01: { mg_scene_type: '내레이션(1인칭)', mg_direction: '보이스오버 + 캐릭터 표정 클로즈업' },
  MG_N02: { mg_scene_type: '서술(3인칭 관찰)', mg_direction: '캐릭터 표정 ECU + 느린 줌인' },
  MG_N03: { mg_scene_type: '대사(직접화법)', mg_direction: '캐릭터 립싱크 컷 + 반응샷' },
  MG_N04: { mg_scene_type: '감정 서술 절정', mg_direction: '슬로우모션 클로즈업 + 빗소리 등 환경음' },
  MG_N06: { mg_scene_type: '공간묘사', mg_direction: '와이드샷 확장 + 카메라 드라이브인' },
  MG_N07: { mg_scene_type: '내적독백(이탤릭체)', mg_direction: '화면 블러 + 보이스오버 (속삭임)' },
  MG_N08: { mg_scene_type: '복선/암시 문장', mg_direction: '의미심장 클로즈업 + 불길한 BGM' },
};

export const HOOK_TAXONOMY: Record<string, HookEntry> = {
  H01: { hook_type_en: 'Question Hook', hook_definition: '시청자에게 직접 질문 또는 미해결 의문 제시' },
  H02: { hook_type_en: 'Reversal Hook', hook_definition: '기대를 뒤집는 충격 정보 또는 장면' },
  H03: { hook_type_en: 'Emotional Shock Hook', hook_definition: '극단적 감정(눈물/분노/공포) 유발 장면 선제 노출' },
  H04: { hook_type_en: 'Information Gap Hook', hook_definition: '핵심 정보를 의도적으로 숨겨 궁금증 유발' },
  H05: { hook_type_en: 'Visual Shock Hook', hook_definition: '강렬한 시각 자극(폭발/변신/스케일) 선제 노출' },
  H06: { hook_type_en: 'Empathy Hook', hook_definition: '시청자 일상 경험과 동일시되는 상황 제시' },
  H07: { hook_type_en: 'Tension Build Hook', hook_definition: '위기감·공포·긴박감을 즉시 조성' },
  H08: { hook_type_en: 'Character Impact Hook', hook_definition: '강렬한 캐릭터 첫 등장 또는 퍼스널리티 충격' },
  none: { hook_type_en: 'No Hook', hook_definition: '훅 없음' },
};
/* eslint-enable mithril/no-raw-hangul */

/**
 * Display labels for the MG dropdown. `MG_TAXONOMY[id].mg_scene_type` is prompt
 * data pinned to the backend table, so the editor renders this typed key map
 * instead. An explicit map (rather than a `mithril_mg_scene_${id}` template)
 * keeps `TranslationKey` checking intact — same convention as
 * `GENRE_LABEL_KEYS` in StorySplitter.tsx.
 *
 * A new MG id added to `MG_TAXONOMY` needs a row here plus a row in
 * public/translations.csv; the editor falls back to the raw id if it is absent.
 */
export const MG_SCENE_LABEL_KEYS: Record<string, TranslationKey> = {
  MG_I01: 'mithril_mg_scene_i01',
  MG_I02: 'mithril_mg_scene_i02',
  MG_I03: 'mithril_mg_scene_i03',
  MG_I04: 'mithril_mg_scene_i04',
  MG_I05: 'mithril_mg_scene_i05',
  MG_I06: 'mithril_mg_scene_i06',
  MG_I07: 'mithril_mg_scene_i07',
  MG_I08: 'mithril_mg_scene_i08',
  MG_N01: 'mithril_mg_scene_n01',
  MG_N02: 'mithril_mg_scene_n02',
  MG_N03: 'mithril_mg_scene_n03',
  MG_N04: 'mithril_mg_scene_n04',
  MG_N06: 'mithril_mg_scene_n06',
  MG_N07: 'mithril_mg_scene_n07',
  MG_N08: 'mithril_mg_scene_n08',
};

/**
 * Canonicalize a genre string for use as a document id.
 * Must match the backend `normalize_genre` (firestore.py) exactly so writes and
 * reads resolve to the same doc.
 */
export function normalizeGenre(genre: string): string {
  return genre.trim().split(/\s+/).join(' ').toLowerCase();
}

/** List the genres that have a production template doc. */
export async function listProductionTemplateGenres(): Promise<string[]> {
  const snapshot = await getDocs(collection(db, COLLECTION));
  return snapshot.docs.map((d) => d.id).sort();
}

/** Get the production template for a genre, or null if absent. */
export async function getProductionTemplate(
  genre: string
): Promise<ProductionTemplate | null> {
  const id = normalizeGenre(genre);
  const snapshot = await getDoc(doc(db, COLLECTION, id));
  if (!snapshot.exists()) {
    return null;
  }
  const data = snapshot.data() as Partial<ProductionTemplate>;
  return {
    genre: data.genre ?? id,
    version: data.version ?? 0,
    updatedBy: data.updatedBy ?? 'unknown',
    slots: (data.slots ?? []).map((s, i) => ({
      order: s.order ?? i,
      structure_slot: s.structure_slot ?? '',
      mg_id: s.mg_id ?? '',
      hook_id: s.hook_id ?? '',
      target_hook_strength: s.target_hook_strength ?? 3,
      shot_type: s.shot_type ?? '',
      angle: s.angle ?? '',
      movement: s.movement ?? '',
      technique: s.technique ?? '',
      color_hex: s.color_hex ?? '',
      notes: s.notes ?? '',
    })),
  };
}

/**
 * Persist edited slots to `production_templates/{genre}` and bump `version`.
 *
 * Re-indexes `order` from the array position so reordering in the UI is the
 * single source of truth. Returns the written template (with new version).
 */
export async function updateProductionTemplate(
  genre: string,
  slots: TemplateSlot[],
  updatedBy: string,
  currentVersion: number
): Promise<ProductionTemplate> {
  const id = normalizeGenre(genre);
  const normalizedSlots = slots.map((s, i) => ({ ...s, order: i }));
  const payload: ProductionTemplate = {
    genre: id,
    version: currentVersion + 1,
    updatedBy,
    slots: normalizedSlots,
  };
  await setDoc(doc(db, COLLECTION, id), payload);
  return payload;
}

/** A fresh, empty slot for the "add slot" action. */
export function emptySlot(order: number): TemplateSlot {
  return {
    order,
    structure_slot: '',
    mg_id: '',
    hook_id: 'none',
    target_hook_strength: 3,
    shot_type: '',
    angle: '',
    movement: '',
    technique: '',
    color_hex: '',
    notes: '',
  };
}
