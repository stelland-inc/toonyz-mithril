// Display labels for the cinematic enums stored on an adapted clip. The stored values are
// English identifiers (`medium_close_up`); screens show these labels instead of the raw id.

type Lang = 'ko' | 'en';

const SHOT_TYPE: Record<string, { ko: string; en: string }> = {
  extreme_close_up: { ko: '익스트림 클로즈업', en: 'Extreme close-up' },
  close_up: { ko: '클로즈업', en: 'Close-up' },
  medium_close_up: { ko: '미디엄 클로즈업', en: 'Medium close-up' },
  medium: { ko: '미디엄 샷', en: 'Medium shot' },
  medium_wide: { ko: '미디엄 와이드', en: 'Medium wide' },
  wide: { ko: '와이드 샷', en: 'Wide shot' },
  extreme_wide: { ko: '익스트림 와이드', en: 'Extreme wide' },
  over_shoulder: { ko: '오버 더 숄더', en: 'Over the shoulder' },
  pov: { ko: '1인칭 시점', en: 'POV' },
};

const CAMERA_MOVEMENT: Record<string, { ko: string; en: string }> = {
  static: { ko: '고정', en: 'Static' },
  pan: { ko: '팬(좌우 회전)', en: 'Pan' },
  tilt: { ko: '틸트(상하 회전)', en: 'Tilt' },
  zoom_in: { ko: '줌 인', en: 'Zoom in' },
  zoom_out: { ko: '줌 아웃', en: 'Zoom out' },
  dolly: { ko: '달리', en: 'Dolly' },
  tracking: { ko: '트래킹', en: 'Tracking' },
  handheld: { ko: '핸드헬드', en: 'Handheld' },
};

const TRANSITION: Record<string, { ko: string; en: string }> = {
  cut: { ko: '컷', en: 'Cut' },
  smash_cut: { ko: '스매시 컷', en: 'Smash cut' },
  fade: { ko: '페이드', en: 'Fade' },
  match_cut: { ko: '매치 컷', en: 'Match cut' },
  whip_pan: { ko: '위프 팬', en: 'Whip pan' },
  dissolve: { ko: '디졸브', en: 'Dissolve' },
};

function label(map: Record<string, { ko: string; en: string }>, value: string | undefined, lang: Lang): string {
  if (!value) return '';
  const entry = map[value];
  if (entry) return entry[lang];
  // Unknown id: show it readable rather than raw snake_case.
  return value.replace(/_/g, ' ');
}

export const shotTypeLabel = (value: string | undefined, lang: Lang) => label(SHOT_TYPE, value, lang);
export const cameraMovementLabel = (value: string | undefined, lang: Lang) => label(CAMERA_MOVEMENT, value, lang);
export const transitionLabel = (value: string | undefined, lang: Lang) => label(TRANSITION, value, lang);
