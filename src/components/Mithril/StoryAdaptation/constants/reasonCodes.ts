import type { ReasonCode } from '../../services/firestore/types';

export interface ReasonCodeOption {
  code: ReasonCode;
  labelEn: string;
  labelKo: string;
  /** What the code is for, shown as the option title on hover. */
  hintEn: string;
  hintKo: string;
}

/**
 * The eight reason codes from the dataset-workflow doc (#733, section 9).
 *
 * Treat this list as provisional. Round one of collection is expected to yield a
 * *corrected taxonomy*, not a prompt rule — a code that collects eleven corrections with
 * eleven unrelated sentences is a bucket that needs splitting, not a finding.
 */
export const REASON_CODES: readonly ReasonCodeOption[] = [
  {
    code: 'CUT-01',
    labelEn: 'Unnecessary scene',
    labelKo: '불필요한 씬',
    hintEn: 'The scene earns no screen time and was removed.',
    hintKo: '화면에 남길 가치가 없어 삭제했습니다.',
  },
  {
    code: 'HOOK-01',
    labelEn: 'Weak opening hook',
    labelKo: '약한 도입 훅',
    hintEn: 'The opening does not grab the viewer fast enough.',
    hintKo: '도입부가 시청자를 충분히 빠르게 붙잡지 못합니다.',
  },
  {
    code: 'ORDER-01',
    labelEn: 'Wrong scene order',
    labelKo: '씬 순서 오류',
    hintEn: 'Beats arrive out of causal or emotional order.',
    hintKo: '인과 또는 감정 흐름의 순서가 어긋났습니다.',
  },
  {
    code: 'EMO-01',
    labelEn: 'Emotion curve off',
    labelKo: '감정선 이탈',
    hintEn: 'The emotional build is flat, rushed, or misjudged.',
    hintKo: '감정의 고조가 평탄하거나 급하거나 잘못 잡혔습니다.',
  },
  {
    code: 'CHAR-01',
    labelEn: 'Character inconsistency',
    labelKo: '캐릭터 불일치',
    hintEn: 'A character acts, speaks, or looks off-model.',
    hintKo: '캐릭터의 행동·대사·외형이 설정과 다릅니다.',
  },
  {
    code: 'SRC-01',
    labelEn: 'Source misread',
    labelKo: '원작 오독',
    hintEn: 'The adaptation contradicts the source text.',
    hintKo: '각색이 원작 내용과 어긋납니다.',
  },
  {
    code: 'END-01',
    labelEn: 'Weak ending / cliffhanger',
    labelKo: '약한 엔딩·클리프행어',
    hintEn: 'The closing beat does not land or does not pull forward.',
    hintKo: '마무리가 힘이 없거나 다음 편으로 끌어당기지 못합니다.',
  },
  {
    code: 'LEN-01',
    labelEn: 'Length / pacing',
    labelKo: '분량·호흡',
    hintEn: 'The scene runs long or short for its place in the episode.',
    hintKo: '해당 위치에 비해 분량이 길거나 짧습니다.',
  },
] as const;

export function getReasonCodeLabel(code: ReasonCode, language: string): string {
  const option = REASON_CODES.find((entry) => entry.code === code);
  if (!option) return code;
  return language === 'ko' ? option.labelKo : option.labelEn;
}
