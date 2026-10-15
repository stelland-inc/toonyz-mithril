/**
 * Cliffhanger guideline presets for the story splitter.
 *
 * Extracted from StorySplitter.tsx so the merged Stage 1 panel (#699) can submit
 * a split without duplicating the text: the presets are the `guidelines` the
 * splitter prompt receives, and they must stay byte-identical between the two
 * entry points or the same story splits differently depending on which screen
 * the user launched it from.
 */
export const GENRE_PRESETS: Record<string, string> = {
  fantasy: `[Core Principles]
클리프행어는 궁금증과 기대감을 폭발시키는 장면입니다.
독자의 궁금증과 기대감을 폭발시키는 **클리프행어(Hook Point)**를 추출하십시오.
주인공 절대 중심 (Protagonist-Centric): 모든 엔딩은 주인공의 시점, 행동, 감정, 반응에서 끝나야 합니다. (조연 시점 금지)
'직전'의 미학 (The "Just Before"): 사건이 터진 후가 아니라, 터지기 0.1초 전의 긴장감을 포착하십시오.
분할용 클리프행어는 파트당 세 개의 클리프행어 중 가장 강렬한 클리프행어여야 합니다.
아래 기준 중 하나를 반드시 충족하는 장면을 찾으십시오.

1. [Growth & Reward] (성장과 보상)
주인공이 성장의 계기(시스템 알림, 아이템 획득, 깨달음)를 얻었으나, 그 구체적인 결과(능력치, 스킬 내용)가 서술되기 직전.

2. [Knowledge Advantage] (지식의 독점)
(전투 외 상황 포함) 주인공이 회귀/빙의/원작 정보/전생의 지식 등을 활용해 남들은 모르는 기연을 선점하거나, 함정을 간파하고 전략적 우위를 점하는 순간.

3. [Dominance & Reversal] (압도와 반격)
무시당하거나 위기에 몰린 상황에서, 주인공이 숨겨둔 힘(히든 카드)이나 전략을 꺼내 들며 상황을 뒤집을 확신을 보여주는 순간.

4. [Plot Divergence] (원작 파괴와 변수)
주인공의 개입으로 인해 알고 있던 미래(원작)와 다른 흐름이 발생하거나, 예측 불가능한 돌발 변수(죽어야 할 자의 생존 등)가 튀어나온 순간.

5. [New Threat & Crisis] (새로운 위협)
사건이 해결되어 안도하는 찰나, 더 거대하고 이질적인 기운이나 적이 등장하여 공포를 다시 불러일으키는 순간.

6. [Critical Action] (결정적 행동)
갈등이 폭발하여 무력을 행사하기 직전, 혹은 전투의 결정타(Critical Hit)가 들어가기 직전의 0.1초 찰나.

7. [Shock & Reaction] (충격과 경악)
주인공의 정체가 드러나거나 충격적인 진실(배신)을 마주했을 때, 혹은 주인공의 능력에 주변 인물들이 경악하는 반응의 정점.

🚫 제외 조건 (Negative Constraints)
다음 상황은 절대 클리프행어로 선정하지 마십시오.
마침표 엔딩: 사건이 완전히 해결되고 주인공이 잠을 자거나 휴식을 취하는 장면. (-5점)
루즈한 연결: 긴장감 없이 평범하게 이동하거나, 의미 없는 대화가 이어지는 도중. (-5점)
타인 시점: 주인공 없이 악당들끼리만 회의하거나 잡담하는 장면. (-5점)`,

  romance: `🌟 [Core Principles] — 반드시 지킬 기본 원칙
1. 주인공 절대 중심 (Protagonist-Centric)

모든 클리프행어는 주인공의 감정·행동·반응·시점에서 끝나야 합니다.
조연/악역 시점 금지.

2. '직전'의 미학 (The Just Before Rule)

사건이 터진 후가 아니라
터지기 0.1초 전에 끊으십시오.
고백 직전, 키스 직전, 비밀 노출 직전 등
가장 뜨거운 순간, 아직 결과가 드러나지 않은 지점.

3. 파트당 1개의 최강 순간만 선정

각 파트에서 사건·감정선 중 가장 폭발적인 순간 하나만 선택합니다.

💗 [Cliffhanger Criteria — 로맨스/로판 전용 7대 기준]

각 클리프행어는 아래 기준 중 하나 이상을 충족해야 합니다.

1. Realization & Turning Point (자각과 변곡점)
주인공이 상대방에 대한 감정을 불현듯 깨닫거나(입덕 부정기 끝), 상대를 이성으로 인식하기 시작한 순간.

2. Secret & Misunderstanding (비밀과 착각)
주인공이 알고 있는 비밀·원작 정보·거짓말 때문에 발생하는 오해, 혹은 상대가 주인공의 비밀을 간파하기 '직전'의 위기.

3. Seduction & Reversal (유혹과 주도권 역전)
항상 수동적이던 쪽이 주도권을 쥐거나, 상대의 평정을 무너뜨리는 유혹/도발의 순간.

4. Twist of Fate (예측 불허의 변수)
계약 관계 종료, 이별 선언, 관계 청산 직전 등 예상한 흐름을 통째로 뒤집는 돌발 변수가 터지기 직전.

5. New Rival & Obstacle (새로운 장애물)
두 사람의 감정이 막 연결되려는 찰나, 서브 남주/여주, 전 연인, 집안 반대 등 관계를 위협하는 강력한 외부 장애물이 등장하는 순간.

6. Critical Intimacy (결정적 스킨십)
첫 키스, 첫날밤, 혹은 그에 준하는 결정적 스킨십이 이루어지기 직전의 0.1초.

7. Truth & Exposure (정체 발각과 충격)
남장·위장·계약 결혼·빙의·회귀 등 주인공의 치명적인 비밀이 드러나기 직전의 위기.

❌ [Negative Constraints — 반드시 제외]

아래 장면은 절대 클리프행어로 선정하지 마십시오.

• 안온한 마무리: 데이트 후 만족하고 각자 집에 가는 장면, 포근하게 잠드는 장면.
• 일상적·영양가 없는 대화: 날씨 얘기, 잡담, 의미 없는 설명.
• 제3자 시점: 하녀·시종·악당끼리만 대화하는 장면. 주인공 부재 신 금지.
• 긴장 없는 이동 장면: 마차/자동차/비행기 등 단순 이동 묘사.
• 사건 완료 후 정리된 엔딩: 이미 해결된 후의 평온한 분위기.`,

  custom: ""
};


/**
 * Map the work's genre (WORK_GENRES, #920) onto a cliffhanger preset.
 *
 * The two genre fields are not the same field. The work genre feeds the
 * adaptation prompt, the direction type and the RAG production-template lookup;
 * the presets here only exist for fantasy and romance. Indexing GENRE_PRESETS
 * with a work genre directly yields `undefined` for most ids, so this maps the
 * ones that line up and returns "" for everything else. "" is the splitter's own
 * no-guidelines path (the proxy defaults `guidelines` to it), not a broken value.
 * "fantasy" stays mapped for projects saved before the split.
 */
const GENRE_TO_PRESET: Record<string, keyof typeof GENRE_PRESETS> = {
  fantasy: "fantasy",
  battle_fantasy: "fantasy",
  romance: "romance",
  romance_fantasy: "romance",
  modern_romance: "romance",
};

export function guidelinesForGenre(genre: string): string {
  const preset = GENRE_TO_PRESET[genre.trim().toLowerCase()];
  return preset ? GENRE_PRESETS[preset] : "";
}
