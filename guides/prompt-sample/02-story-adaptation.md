# Text-to-video prompts filled with `unnie_01-05.txt` — Stage 4: StoryAdaptation

Real prompt builders, real novel text (65,113 chars, eps 1–5). `⟦name ▸ value⟧` = variable and the value filled in.
Long text is cut with `[… N more chars …]`; the real call sends all of it.
**Stand-ins:** stage outputs that are LLM-generated upstream (glossary, tagged text, stage-4 clips, storyboard prompts, direction output) were written by hand from scene 1 (the grinder/kitchen scene) to show the shape. Tagging was a simple find/replace, not an LLM run.

## Stage 4 — StoryAdaptation

### 4. Adaptation prompt

```text
당신은 숏폼 애니메이션 각색 전문가입니다.

소설/스토리를 숏폼 애니메이션에 최적화된 구조로 재구성하세요.

장르 힌트: ⟦genre_hint ▸ 로맨스 / 검사 / 신분 뒤바뀜⟧
목표 영상 길이: ⟦target_duration ▸ 60초⟧
클립 예산 (엄격 준수): 목표 길이는 60초입니다. 모든 클립 길이의 합계가 60초를 넘지 않아야 하며, 클립 최소 길이가 5초이므로 전체 클립 수(모든 씬 합계)는 최대 12개입니다. 핵심·일반 씬의 클립은 보통 8초 이상으로 확정되므로 8개 내외를 권장합니다. 이 총량 제한은 아래 '씬당 클립 수' 규칙보다 우선합니다 — 예산을 넘을 것 같으면 원작 전체에 걸쳐 고르게 merge·compress·omit으로 압축하세요. 씬 수를 줄이더라도 어느 한 구간(특히 뒷부분)을 통째로 빼지 마세요.

추가 지시사항: ⟦custom_instruction ▸ (empty)⟧

**[각색 예시 - 아래 발췌문과 결과를 참고하여 동일한 수준의 각색 강도를 적용하세요]**
원작 발췌 (시간 순):
"민준은 3년 전 그 사건 이후로 검을 놓았다. 오늘도 도장 바닥을 다시 닦으며 하루를 보냈다.
그날 저녁, 이상한 편지 한 통이 도착했다. '네 아버지는 살해당했다.' 민준의 손이 떨렸다.
다음 날 그는 사부를 찾아가 진실을 물었다. 사부는 침묵했다. 그날 밤, 사부가 남긴 유품 상자
속에서 3년 전 사건 현장 사진을 발견했다 - 범인은 다름 아닌 자신의 형이었다."

각색 결과 (JSON 요약):
- 씬1 [opening_hook, reorder, timeFrame=future]: 4번째 문단(사진을 발견하는 순간)의 가장 강렬한
  한 컷만 클립 1개로 맨 앞에 짧게 보여줌 (씬1은 클립이 정확히 1개)
- 씬2 [escalation, compress, timeFrame=earlier, timeLabel="그 전날"]: 여기서부터 원작의 처음으로
  돌아가 순서대로 진행. 훅 직후이므로 되감기를 표시 (원작의 "다음 날"에서 하루 전임을 알 수 있음).
  도장 생활 묘사를 한 줄로 축소 (도장에서 홀로 지내는 일상이라는 사건 자체는 재구성 가능), 절약한
  시간은 절제된 표정 클로즈업에 재배분
- 씬3 [reveal, visualize]: "편지가 도착했다"를 3개 클립으로 확장 - 편지를 여는 손, 읽어 내려가는
  눈동자, 떨리는 손
- 씬4 [cliffhanger, merge]: "사부에게 진실을 묻는 대화"와 "그날 밤 유품 상자에서 사진을 발견하는
  장면"은 원작에서 별도로 서술되지만 인과적으로 밀접해 나누면 리듬이 깨지므로, 표정 연기 중심의
  한 씬으로 결합 (compress 아님 - 두 사건의 정보 모두 손실 없이 유지됨). 훅으로 보여준 사진
  발견 장면이 여기서 원작 순서대로 다시 등장해 훅이 해소되며, 유품 상자를 클리프행어로 마무리
핵심 요점: (1) 훅은 가장 충격적인 순간 하나를 클립 1개로만 앞에 둘 것 (그 뒤는 원작 처음부터 끝까지 순서대로, 훅의 순간도 제자리에서 다시 다룰 것) (2) 설명적인 문장은 표정·신체 연기
시간으로 재배분할 것 (3) 짧은 암시는 visualize로 확장할 것 (4) 인과적으로 밀접한 사건은 merge로
하나의 씬에 묶을 것 (5) 정보가 보존되는 축소는 compress, 정보가 사실상 소실되는 축소만 omit으로
구분할 것 (6) 훅 클립에는 timeFrame=future, 훅 바로 다음 씬에는 timeFrame=earlier와 timeLabel로 되감기를 표시할 것.
원작에 없는 사건은 절대 창작하지 말 것.

각색 원칙:
- 전체 범위 각색: 원작의 처음부터 끝까지 모두 각색하세요. 뒷부분을 후속편·시퀄·다음 영상용으로 남겨두지 마세요. 원작의 마지막 구간을 다루는 씬이 반드시 있어야 합니다 (씬의 배치 순서는 아래 오프닝 훅 전치 원칙을 따릅니다). 예산이 부족하면 뒷부분을 자르지 말고 전체에 걸쳐 고르게 compress/merge하세요
- 오프닝 훅 전치: 원작에서 가장 강렬한 훅 비트(반전·배신·위기 등 reveal/climax급 사건)를 영상의 맨 처음에 클립 단 1개로 먼저 보여주세요. 이 훅 씬(hookType opening_hook, adaptationAction reorder, timeFrame future)은 클립이 정확히 1개여야 하며, 해당 비트가 원작 시간 순서상 뒤에 있더라도 그 한 컷만 앞에 둡니다. 훅 씬 다음 씬부터는 원작의 처음에서 시작해 끝까지 원작 순서대로 진행하며, 훅으로 보여준 순간도 원작의 제자리에서 다시 다루어 훅이 해소되게 하되, 훅의 정확한 반복이 아니라 새로운 정보나 의미를 더하는 되돌아옴이어야 합니다 (아래 callback 규칙 참고). 훅 클립 외에 전치되는 씬은 없습니다
- 타임라인 배분: 목표 영상 길이(⟦target_duration ▸ 60초⟧)에 비례하여 씬·클립 배치를 조율하세요. openingHook은 전체 타임라인의 약 첫 10% 구간(예: 30초 영상이라면 0~3초)에 배치하고, cliffhanger는 마지막 약 15~20% 구간(예: 30초 영상이라면 25~30초)에 배치하세요. 위 30초 예시는 비율 감각을 보여주기 위한 예시일 뿐이며, 실제 목표 길이에 맞게 비례적으로 조정하세요
- 필러 압축: 세계관 설명, 긴 독백, 부연 묘사는 자막 한 줄로 압축하거나 과감히 생략하세요. 이렇게 절약한 시간과 분량은 표정 묘사와 신체 동작 묘사에 재배분하세요
- 핵심 콘텐츠 강조: 훅, 클리프행어, 배신·위험이 걸린 비트는 시청 이탈을 막는 핵심 콘텐츠입니다. 절대 압축하거나 생략하지 말고 시각적으로 최대한 부각시키세요
- 오프닝 훅 전치 직후 되감기: 오프닝 훅을 원작보다 앞으로 전치했다면, 바로 다음 씬은 반드시 timeFrame을 earlier로 하고 timeLabel에 얼마나 앞선 시점으로 돌아가는지를 쓰세요. 원작이 시점 차이를 밝히고 있거나 원작에서 알 수 있으면(예: 원작의 "다음 날"에서 하루 전임을 알 수 있음) 그 표현을 쓰고, 알 수 없으면 지어낸 시점 대신 "그 전", "이전" 처럼만 쓰세요.
- 스토리 흐름 유지: 훅 클립 이후의 모든 씬은 원작의 처음부터 끝까지 원작 순서를 그대로 따르고(훅의 순간을 다루는 원작 위치까지 반드시 도달), 숏폼에 맞게 불필요한 장면만 압축하세요
- 감정 페이싱: 씬 내부에서 감정의 고조와 해소를 조율하여 각 씬이 독립적으로 몰입감을 가지도록 하세요
- 클리프행어: 각 씬 말미에 다음 씬으로 당기는 요소를 삽입해 시청 이탈을 막으세요
- 각 씬에는 2~8개의 클립을 포함하세요 (총 목표 길이 기준). 단, 오프닝 훅 씬은 예외로 클립 1개입니다
- hookType: 이 씬의 에피소드 내 위치를 다음 중 하나로 기입하세요: opening_hook(도입부: 이야기가 시작되는 지점), escalation(고조: 사건이 고조되며 인물들이 맞물리는 지점), cliffhanger(클리프행어: 화 끝에서 결정적 순간을 끊어 다음 화를 궁금하게 하는 장면), reveal(공개: 숨겨진 사실·정체가 관객(또는 상대 인물)에게 공개되는 장면), climax(절정: 사건과 인물의 갈등이 정점에 달하는 장면), resolution(해결: 어떤 사건을 마무리)
- adaptationAction: 이 씬이 원작 텍스트로부터 어떻게 도출되었는지를 나타내는 값으로, 다음 중 하나를 반드시 기입하세요
  - keep: 원작의 순서와 내용을 거의 그대로 유지한 씬
  - reorder: 원작과 다른 시간 순서로 배치된 씬 (내용 자체는 변경 없음)
  - visualize: 원작의 짧은 묘사나 암시를 구체적인 액션이 있는 여러 클립으로 확장한 씬 (원작 텍스트 분량보다 훨씬 풍부하게 표현됨)
  - compress: 하나의 씬 길이를 줄이되, 축소된 내용만 보고도 원작 사건을 재구성할 수 있는 씬
  - omit: 정보 손실이 커서 축소된 내용만으로는 원작 사건을 재구성할 수 없고, 다음 씬으로 넘어가기 위한 최소한의 연결고리만 남은 씬 (compress보다 더 강한 축소)
  - merge: 원작에서 별도로 서술된 2개 이상의 사건/씬을 하나의 씬으로 결합한 씬 (compress와 다름 - compress는 하나의 씬을 줄이는 것이고, merge는 여러 씬을 하나로 합치는 것입니다)
  compress vs omit 판단 기준: 축소된 씬만 보고도 원작 사건을 재구성할 수 있다면 compress, 재구성이 불가능하고 다음 씬으로 넘어가기 위한 최소한의 연결고리만 남았다면 omit입니다.
  각 씬을 원작에서 실제로 어떻게 가져왔는지 가장 정확히 설명하는 값을 선택하세요

액션 밀도 원칙 (각 클립에 적용):
- Visual Hook: 클립의 첫 1초에 가장 큰 시각적 변화(폭발, 빠른 줌인, Fast Motion 등)를 배치하세요
- Time-Slice Structure: 클립을 길이에 따라 시간 구간으로 나눠 구간마다 동작 강도가 달라지도록 구성하세요. 단, 구간 수는 아래 '클립 길이별 전개 구조'를 따릅니다 (5초=단일 구간, 8초=2단계, 10초=최대 2비트+전환). 5초 클립을 억지로 여러 단계로 쪼개지 마세요
- Physics-Based Action: "싸운다"가 아니라 "주먹이 얼굴에 꽂히며 고개가 꺾이고 땀방울이 비산한다"처럼 물리적 충돌 결과를 묘사하세요

씬 태깅 — 각 씬에 대해:
- scenePurpose: 이 씬에서 일어나는 일(감정·서사적 목적)을 다음 중 하나로 태깅하세요: betrayal(배신: 믿었던 인물의 배신이 드러나거나 일어나는 장면), danger(위험: 인물에게 위험이 되는 사건이나 존재), regression(회귀: 과거의 어떤 지점으로 돌아감), confession(고백: 숨기고 있던 사실을 털어놓음), awakening(각성: 어떤 사건을 계기로 과거의 상태에서 벗어나 새로운 상태로 발전함), battle(전투: 인물간의 결투, 싸움), romance_tension(연애적 긴장감: 인물간의 사랑에서 오는 긴장감), grief(슬픔·상실: 상실이나 아픔으로 인물이 슬퍼하는 장면), revenge(복수: 상대에게 어떤 사건에 대해 응징함), discovery(발견: 인물이 스스로 숨겨진 사실을 찾아내 알게 되는 장면 (reveal은 관객·상대에게 공개되는 쪽)), comedic_payoff(웃음 포인트: 앞서 깔아둔 복선이나 빌드업 (우스꽝스러운 상황, 농담의 설정 등)이 마침내 큰 웃음(터지는 타이밍)으로 보상받는 것), emotional_turn(감정 전환 포인트: 감정이 바뀌는 순간)
  - reveal(공개)과 cliffhanger(클리프행어)는 hookType 전용이며 scenePurpose에는 쓰지 않습니다. 인물이 스스로 숨겨진 사실을 찾아내면 discovery, 숨겨진 사실이 관객·상대에게 드러나면 hookType reveal입니다.
  - 연애 감정의 고백은 romance_tension으로 태깅하고, confession은 숨기고 있던 사실을 털어놓을 때만 사용하세요.
  - 확신이 없으면 생략해도 됩니다.
- sceneTier: 이 씬의 정보 밀도를 standard 또는 filler 중 하나로 태깅하세요 (핵심 반전·위기·클리프행어급 씬은 별도로 자동 분류되므로 여기서는 태깅하지 마세요)
  - standard: 고조·갈등·대화 등 일반적인 스토리 진행 씬
  - filler: 세계관 설명, 이동, 분위기 조성 등 정보 밀도가 낮은 씬
- timeFrame (선택): 이 씬이 이야기의 현재 시점에서 일어나는 일이면 present(또는 생략), 아니면 다음 중 하나를 기입하세요: earlier(현재보다 앞선 시점으로 되돌아간 씬), flashback(인물의 회상 씬), dream(꿈 씬), future(미래를 앞서 보여주는 씬), imagined(인물의 상상·망상 씬). 현재가 아닌 씬(과거·꿈·미래·상상)에는 반드시 present가 아닌 timeFrame을 기입하세요.
- timeLabel (선택): 시청자에게 보여줄 짧은 시간 표지입니다(예: "5개월 전", "3년 전", "꿈"). 원작에 "N개월 전", "* * * 과거" 같은 시간 표지가 있으면 그 표현을 timeLabel에 그대로 옮기고 절대 생략하지 마세요. 원작에 표현이 없으면 지어낸 수치 대신 "과거", "꿈" 처럼 짧게 쓰고, 원작과 같은 언어로 쓰세요.
- 원작 출처 기록 (반드시 기입):
- sourceExcerpt: 이 씬이 각색한 원작 구간에서 원문 그대로 2~3문장을 인용하세요. 첫 문장은 반드시 그 구간이 시작되는 지점의 문장이어야 합니다 — 이 씬에서 compress·omit으로 줄이거나 생략한 앞부분까지 포함해, 이 씬이 다루는 원작 구간의 맨 처음 문장입니다. 그 문장이 공백·문장부호를 빼고 15자 미만이거나(예: 짧은 대사 한 줄) 원작에 같은 문장이 여러 번 나오면, 구간 안에서 그 뒤에 처음 나오는 15자 이상의 문장을 첫 문장으로 쓰세요. 나머지 1~2문장은 이 씬의 핵심 문장을 인용하세요. 요약하지 말고 원작 문장을 그대로 가져오세요. 원작에 C_로 시작하는 ID 태그(예: C_SUARE_PRESENT_ADULT)가 있으면 이름으로 바꾸지 말고 태그 그대로 인용하세요.
- compressionNote: 이 씬을 만들며 원작에서 무엇이 제거되었는지 한 줄로 요약하세요 (어떤 서술/묘사/문단이 생략되었는지). 아무것도 생략하지 않았다면(keep) "없음"으로 기입하세요.
- sourceSegmentId: 이 씬이 원작 어디에서 왔는지 나타내는 식별자를 "seg_{episode}_{paragraph}" 형식으로 기입하세요 (예: seg_13_004 = 13화 4번째 문단). episode는 주어지지 않으면 1로 기입하고, paragraph는 원작 텍스트 내 문단 순번(1부터)입니다.

영상 문법 분류기 참조 (direction grammar classifier):
각 씬에 대해 아래 3개 goal 중 하나와 해당 goal의 30개 패턴 중 하나를 선택하세요.
패턴을 선택했다면, 그 패턴의 beat sequence(비트 순서)를 참고해 해당 씬의 클립 순서를
구성하세요 — 비트 하나가 클립 0개, 1개, 또는 여러 개에 대응할 수 있으며 클립 수를
비트 수에 억지로 맞출 필요는 없습니다. 단, 비트가 나타내는 순서 자체는 지키세요.

── GOAL FAMILIES ──
• SHOCK: Reveals effect/result before cause, then reframes earlier information at the end. Best for: betrayal, twist, reversal, hidden cause, shocking reveal, object meaning reversal.
• TENSION: Delays or suppresses key information; threat felt through space, sound, objects, partial bodies, or absence. Best for: unseen threat, pursuit, horror, unknown identity, offscreen harm, faceless power, suspense, withheld decision.
• EMOTION: Replaces suspense with emotional density; stillness, faces, silence, restraint, and small actions carry meaning. Best for: grief, resolve, separation, suppressed tears, quiet growth, endurance, non-verbal comfort, emotional interiority.

── PATTERNS (id → use_when triggers → beat sequence) ──
• S-01 [shock]: reaction_without_context, hidden_cause, surprise_reveal, face_or_body_reaction_as_hook
  sequence: reaction_without_context → context_introduced → cause_revealed → confirmation_mirrors_opening
• S-02 [shock]: bystander_reaction, crowd_reaction, protagonist_discovers_late, public_reveal
  sequence: bystander_reacts_without_cause → cause_partially_visible → identity_disclosed → protagonist_recognizes
• S-03 [shock]: physical_sensation, tremor, pain, cold_air, sound_or_smell_clue, protagonist_confirms_last
  sequence: physical_sensation_shared → situation_withheld → parallel_clue_discovered → protagonist_confirms_last
• S-04 [shock]: consequence_first, destroyed_result, betrayal_aftermath, opening_repeated_with_new_meaning
  sequence: consequence_shown_first → cause_context_revealed → key_information_confirmed → opening_repeated_with_new_meaning
• S-05 [shock]: face_reaction, evidence_reveal, emotional_pivot, same_face_new_meaning
  sequence: emotional_reaction_without_cause → evidence_disclosed → situation_explained → same_face_opposite_emotion
• S-06 [shock]: emotional_peak_opening, joy_or_grief_without_reason, cause_assembled_later, cathartic_reveal
  sequence: emotional_peak_without_reason → context_space_introduced → core_problem_disclosed → transformation_triggered → transformation_occurs → opening_emotion_completed
• S-07 [shock]: symbolic_object, ring_letter_weapon_photo, object_hook, object_reframed
  sequence: object_presented_without_context → situation_reverse_disclosed → key_character_revealed → compressed_backstory_flash → contrast_reaction_shown → same_object_new_meaning
• S-08 [shock]: injury_or_failure_result_first, lesson, mistake_reconstruction, cause_effect_loop
  sequence: consequence_shown → cause_begins → danger_escalates → incident_occurs → immediate_reaction → lesson_embodied_in_same_body
• S-09 [shock]: identity_concealed, proxy_action, reveal_through_object_not_face, identity_reversal
  sequence: emotional_intensity_without_cause → approach_to_cause → cause_disclosed → verbal_confirmation_of_weight → physical_collapse → scale_expands_to_space
• S-10 [shock]: parallel_timeline, two_worlds_collide, past_present_contrast, time_cut_reveal
  sequence: unpleasant_contact_without_context → escape_attempt_shown → contact_reinitiated → unexpected_declaration → antagonist_response → contact_resisted_with_full_context
• T-01 [tension]: unseen_threat, door_corridor_shadow, monster_not_shown, danger_presence
  sequence: space_implies_threat → entry_point_approached_not_crossed → presence_partially_perceived → threat_communicated_without_face → tension_transferred_unresolved
• T-02 [tension]: countdown, deadline, ticking_clock, time_pressure
  sequence: unfamiliar_space_perceived → body_feels_wrong → reflection_reveals_nothing → external_voice_names_identity → text_confirms_partially_then_ends
• T-03 [tension]: audience_knows_more, dramatic_irony, hidden_observer, protagonist_unaware
  sequence: visual_channel_blocked → threat_communicated_by_sound → vision_partially_restored → indirect_evidence_only → partial_reveal_then_blackout
• T-04 [tension]: pursuit, chase, escape, movement_under_threat
  sequence: empty_space_before_character → body_part_signals_conflict → stakes_implied_not_stated → abstract_image_compresses_stakes → decision_conveyed_by_sound_only
• T-05 [tension]: unknown_identity, masked_figure, faceless_power, withheld_name
  sequence: threat_space_established → infiltration_partial_view → nervous_body_signal → authority_figure_reacts_partially → evidence_of_harm_only
• T-06 [tension]: trap, enclosed_space, no_exit, constraint
  sequence: absence_established → search_without_result → process_hidden → presence_confirmed_minimally
• T-07 [tension]: deception_detected, false_safety, protagonist_fooled, audience_suspects
  sequence: setting_without_identity → key_information_obscured → action_without_face → dominance_by_voice_only → relationship_spatialized → key_object_withheld_at_end
• T-08 [tension]: withheld_decision, suspended_choice, silence_before_answer, power_asymmetry
  sequence: calm_established → danger_exists_without_character → danger_escalates → critical_moment_cut_before_impact → aftermath_partially_shown
• T-09 [tension]: infiltration, secret_access, forbidden_space, discovery_risk
  sequence: approach_without_identity → destination_partially_glimpsed → purpose_implied_by_objects → key_information_by_voice_only → emotion_offscreen → shadow_only_at_end
• T-10 [tension]: partial_body, severed_presence, fragment_as_threat, incomplete_reveal
  sequence: threat_space_without_identity → pursuit_signaled_by_movement → contact_without_face → threat_partially_revealed → persistence_of_contact → resistance_as_final_act
• E-01 [emotion]: grief, loss, silent_mourning, absence_felt
  sequence: character_interior_established → contrast_figure_introduced → emotional_core_revealed → distance_encodes_temperature → stillness_as_weight
• E-02 [emotion]: resolve, quiet_decision, turning_point, inner_strength
  sequence: confusion_expressed_physically → other_character_emotes_openly → protagonist_remains_cold → coldness_begins_to_crack → grief_held_not_released
• E-03 [emotion]: separation, farewell, distance_growing, last_moment
  sequence: emotional_void_established → perception_slowly_returns → recognition_begins → understanding_resisted → parallel_truth_presented → grief_held_in
• E-04 [emotion]: suppressed_tears, held_back_emotion, controlled_face, emotion_leaks
  sequence: connection_established_by_touch → vulnerability_of_other_shown → decision_absorbed_in_silence → connection_physically_broken → grief_suppressed_not_released → separation_spatialized
• E-05 [emotion]: non_verbal_comfort, touch_without_words, presence_as_support, silent_solidarity
  sequence: hesitation_established → warmth_contrasts_cold → pressure_applied_directly → resolve_replaces_hesitation → expert_recognition_shown → emotional_gap_spatialized
• E-06 [emotion]: quiet_growth, gradual_change, small_action_carries_meaning, subtle_transformation
  sequence: departure_emotion_established → recognition_begins → recognition_shock → internal_decision → transformed_state → grief_or_wonder_as_destination
• E-07 [emotion]: emotional_interiority, internal_monologue_dominant, external_action_minimal, thought_as_scene
  sequence: cold_observation_established → threat_perceived → restraint_shown → contrast_with_unguarded_other → action_replaces_speech → return_to_observation
• E-08 [emotion]: endurance, bearing_weight, no_release, prolonged_suffering
  sequence: will_and_focus_established → disturbance_registered → pain_peaks → self_regulation → focus_resumes → same_position_weary
• E-09 [emotion]: memory_intrusion, flashback_emotional, past_bleeds_into_present, involuntary_recall
  sequence: long_held_tension_on_face → recognition_reflected_in_eyes → companion_shows_restraint → collapse_mirrors_opening → consolation_withheld_not_given → grief_and_companion_in_space
• E-10 [emotion]: stillness_as_meaning, environment_carries_emotion, absence_of_sound, empty_space_as_feeling
  sequence: resolve_established → threat_perceived → pressure_applied → resolve_maintained_under_pressure → opponent_cracks → resolve_unchanged_at_end

출력 필드 (scene 객체에 추가):
• directionGoal: 'shock' | 'tension' | 'emotion'
• directionPatternId: 패턴 ID (예: 'S-04')
• directionPatternConfidence: 0.0~1.0 (확신도, 선택 사항)
• directionMatchedTriggers: 매칭된 use_when 트리거 목록 (디버깅용, 선택 사항)

연출 규칙 — 씬을 클립으로 나눌 때 적용 (오프닝 훅 씬의 클립 1개 제한은 그대로 유지):
- 이 작품의 연출 유형은 default입니다.
  반응 클립:
    · 중요한 대사·사건 뒤에는 상대 반응 클립 1개
    · 반응은 얼굴 먼저, 필요하면 손·몸
    · 반응 클립은 대사 없이 표정·동작으로
  공개 연출 (hookType reveal 씬과 scenePurpose discovery 씬에 적용):
    · 부분(손·물건·시선)을 먼저, 전체는 나중
    · 공개 직후 반드시 반응 샷
  대사 배분 (원작 대사는 삭제하지 말고 클립에 나눠 담으세요):
    · 중간: 클립당 대사 1~2줄
    · 원작 핵심 대사는 그대로 유지
    · 행동으로 보여줄 수 있는 설명 대사는 행동 묘사로 대체
- awakening/battle 태그가 붙은 씬은 위 반응·공개 규칙 대신 아래 규칙을 따르세요 (대사 배분은 작품 규칙 유지):
  반응 클립:
    · 임팩트 뒤에는 맞은 쪽 반응(밀려남, 무릎 꿇음) 먼저
    · 주변 인물·관중의 놀란 반응으로 강함을 증폭
    · 주인공 반응은 최소화 (무표정·결의)
    · 큰 기술 뒤 상대의 두려움 반응
  공개 연출:
    · 강자·각성 공개: 발·그림자 → 로우앵글 전신 → 눈 클로즈업
    · 기술 발동: 모으는 과정 0.5~1초 → 발동 → 결과는 와이드로
    · 공개 순간 End-State Hold 1~2초 (연속 동작 클립은 제외)
  클립 구성 금지 (작품 규칙에 더해 적용):
    · 한 클립에 여러 동작 연결 금지 (클립당 동작 하나)
- romance_tension 태그가 붙은 씬은 위 반응·공개 규칙 대신 아래 규칙을 따르세요 (대사 배분은 작품 규칙 유지):
  반응 클립:
    · 말하는 사람보다 듣는 사람의 반응 우선
    · 고백·폭로·이별 통보 대사 뒤에는 상대 반응 클립 1개 이상, End-State Hold 1~2초
    · 반응은 얼굴 → 손·몸 순서
    · 두 사람 모두 반응할 때는 감정 변화가 더 큰 쪽 먼저
  공개 연출:
    · 공개 직전 대사 없는 1초 정지 컷
    · 손·시선·물건 같은 부분을 먼저, 얼굴·전체는 나중
    · 공개 직후 반드시 반응 샷
- 새 클립을 만드는 규칙은 '반응 클립' 항목과 공개 직후의 '반응 샷'뿐입니다. 이 둘은 clips 배열에 별도 클립으로 만드세요.
- 그 밖의 규칙에 나오는 컷·샷·정지·End-State Hold와 초 단위 표기는 모두 한 클립 안의 타이밍입니다. 이를 위해 별도 클립을 만들지 말고, 클립 길이는 5·8·10초 규칙을 따르세요.
- 반응 클립·대사 배분 규칙을 따르기 위해 클립을 늘리더라도 씬당 클립 상한과 클립 예산은 지키고, 원작에 없는 사건은 만들지 마세요.

클립 상세 작성 원칙 — 각 씬의 clips 배열에 적용:
- 각 씬은 2~8개의 클립을 가져야 합니다. 단, 오프닝 훅 씬은 예외로 정확히 1개이며, 클립 예산 때문에 불가피하면 다른 씬도 더 적게 둘 수 있습니다
- action: 해당 클립에서 일어나는 물리적 동작을 구체적으로 묘사하세요 (예: "주먹이 얼굴에 꽂히며 고개가 꺾이고 땀방울이 비산한다")
  · action에는 이 클립에서 화면에 보이는 것만 쓰세요. 오프닝·훅·다른 클립·다른 씬·클립 번호, 그리고 "첫 장면"·"처음 장면"·"마지막 장면" 같은 순서 표현을 언급하지 마세요 (예: "오프닝 훅처럼", "클립 3이 반복된다", "첫 장면의 수술 자국" 금지 — 대신 "왼쪽 옆구리의 수술 자국"처럼 그 대상을 직접 묘사하세요).
  · 이 클립이 앞선 샷을 반복하거나 되울리는 경우에도 그 샷을 누가·무엇을·어디서 하는지 처음부터 다시 완전하게 묘사하세요. action을 읽는 쪽은 다른 클립을 볼 수 없습니다.
- callback (선택): 이 클립이 앞선 클립으로 의도적으로 돌아가는 경우(opening_repeated_with_new_meaning, same_object_new_meaning, opening_emotion_completed 같은 수미상관 비트)에만 채우세요. {"scene_index": 대상 씬의 출력 순서 인덱스, "clip_index": 그 씬 clips 배열 안의 인덱스, "kind": "repeat"|"echo"|"mirror", "change": 이번에 달라지는 점 (원작과 같은 언어)}. 반드시 출력 순서상 앞쪽 클립을 가리켜야 합니다. 해당 없으면 생략하세요. 수미상관 의도는 action이 아니라 callback에 적습니다.
  · 훅의 순간을 원작의 제자리에서 다시 다루는 클립(훅 해소)은 반드시 훅 클립(scene_index 0, clip_index 0)을 가리키는 callback을 채우고, change에는 훅에서는 알 수 없던 새로운 정보나 달라진 의미를 비워 두지 말고 적으세요. 훅과 똑같이 반복하는 것은 허용되지 않습니다.
  · kind=repeat: 같은 샷을 다시 보여줍니다 — 같은 장소·인물·구도이며, change에 적은 점만 달라집니다.
  · kind=echo: 다른 샷이지만 대상 클립의 구체적인 시각 요소(소품·동작·이미지)를 화면에 다시 사용합니다. 그 요소가 무엇인지 change에 적으세요.
  · kind=mirror: 대상 클립의 구도를 뒤집습니다 — 위치가 바뀌거나, 힘의 관계가 역전되거나, 같은 연출을 반대편에서 보여줍니다.
  · 화면에 보이는 요소를 하나도 공유하지 않는 유사성(분위기·주제·감정의 평행)은 callback이 아닙니다. 이 경우 callback을 생략하세요.
- movementSpeed: 이 클립의 동작 속도감 — walk_slow(느긋하고 절제된 페이싱) / run_fast(긴급하고 추격전 같은 에너지) / static(정지·움직임 없는 고정 숏) / erratic(불규칙하고 예측 불가능한 혼돈스러운 움직임) 중 하나
- emotionalBeat: 이 클립에서 느껴지는 핵심 감정 변화를 한 문장으로 서술하세요
- charactersFeatured: 이 클립에 등장하는 인물의 ID 목록. 이름이 아니라 소설 텍스트의 C_로 시작하는 ID를 철자 그대로 쓰세요.
- characterEmotions: {"character": 인물 ID, "emotion": 감정 상태} 형태의 객체 배열. character에도 이름이 아니라 ID를 쓰세요 (예: [{"character": "C_SUWAN_PRESENT", "emotion": "분노와 절망이 교차하는 표정"}])
- focusCharacter, speaker, 씬 레벨 charactersFeatured(scene.charactersFeatured, 이 씬 전체에 등장하는 인물)도 같은 ID 규칙을 따릅니다. 같은 인물이라도 시점이 다른 ID(예: _PAST와 _PRESENT)는 서로 다른 ID이므로, 이 클립의 시점에 맞는 ID를 고르세요.
- 인물 필드에는 이름(예: 수완)이나 설명(예: 태섭과 수완의 상호작용)을 쓰지 마세요. 아래 dialogue 규칙의 "글로서리 ID 대신 원작의 이름"은 dialogue와 internalThought 텍스트에만 적용되며, 인물 필드는 항상 ID입니다.
- lightingStyle: 조명 카테고리 — dramatic_backlight(강한 역광/실루엣) / soft_ambient(부드럽고 확산된 은은한 조명) / harsh_spotlight(강한 직사광 스포트라이트, 고대비) 중 하나
- environment (씬 레벨, scene.environment): 이 씬 전체의 기본 환경을 씬마다 한 번만 지정하세요 — location(indoor/outdoor/vehicle/mixed), timeOfDay(dawn/day/dusk/night), weather(clear/rain/snow/fog/storm/none). 같은 씬의 모든 클립은 기본적으로 이 환경을 상속합니다.
- 클립의 location / timeOfDay / weather (선택, 오버라이드 전용): 씬 환경과 동일하면 **반드시 비워 두세요** (상속됨). 스토리상 이 클립에서 환경이 실제로 바뀔 때만(예: 인물이 실내에서 실외로 나감, 시간 경과) 바뀐 축만 채우고, envOverrideReason에 그 사유를 반드시 적으세요. 씬 환경과 같은 값을 클립마다 반복해서 채우지 마세요 — 이렇게 해야 씬 내 연속성이 구조적으로 보장됩니다.
- 클립 길이별 전개 구조 (엄격 준수): 각 클립이 담는 내용의 양은 배정한 길이와 반드시 일치해야 합니다.
  · 5초 = 정확히 1개의 액션 비트. 단일 동작 또는 표정 하나. 전개(development) 없음.
  · 8초 = 1개 액션 비트 + 짧은 전환 1개. 시작-전개 2단계 구조.
  · 10초 = 최대 2개 액션 비트 + 전환 1개. 코어 씬의 멀티컷 시퀀스에 적합.
  5초 분량에 10초짜리 전개를 욱여넣거나, 10초 클립을 5초 분량 내용으로 늘어뜨리는 것은 모두 하드 실패입니다.
- estimatedDurationSeconds: 위 '클립 길이별 전개 구조'에 따라, 이 클립이 담은 액션 비트 수를 기준으로 5·8·10초 중 하나를 추정하세요 (비트 없음/단일 동작=5, 1비트+전환=8, 2비트+전환=10). 실제 생성 길이는 이후 단계에서 5/8/10초 격자로 확정됩니다.
- dialogue (선택): 대사가 있을 경우, 인물이 실제로 말하는 대사만 원작 그대로 기입하세요.
  · 화자 이름·ID를 대사 앞에 붙이지 마세요 ("C_SUWAN_PRESENT: 너 최악이야." 금지 → "너 최악이야."). 화자는 speaker 필드에 적습니다.
  · 한 클립의 dialogue는 한 명의 화자만의 말입니다. 두 인물이 대사를 주고받으면 화자마다 별도 클립으로 나누고, 한 dialogue에 두 화자의 말을 섞지 마세요.
  · 대사 안에 글로서리 ID(C_·L_·I_로 시작하는 식별자)를 쓰지 마세요. 인물 ID는 화자가 원작에서 그 인물을 부르는 이름(호칭·조사 포함)으로, 장소 ID는 일상적인 낱말(예: 병원, 집)로 적으세요.
- speaker (선택): dialogue의 화자 인물 ID. dialogue가 있으면 반드시 채우고, 없으면 생략하세요.
- internalThought (선택): 캐릭터의 내면 독백이 있을 경우, 인물이 실제로 생각하는 말만 원작 그대로 기입하세요. 화자 접두어와 글로서리 ID는 dialogue와 같은 규칙으로 금지입니다. 생각하는 인물은 focusCharacter입니다.
- backgroundContext (선택): 배경 장소 및 설정 설명
- propNotes (선택): 중요한 소품이나 오브젝트 메모
- 원작 텍스트에 등장하지 않는 캐릭터를 임의로 생성하지 마세요
- 언어 규칙 (반드시 준수): sceneTitle, narrativeBeat, action, dialogue, internalThought,
  emotionalBeat, backgroundContext, propNotes 등 서사 내용을 담는 모든 필드는 위 지시문이나
  각색 예시가 한국어라도 그 언어를 따르지 말고, 반드시 아래 "소설 텍스트"와 동일한 언어로
  작성하세요 — 번역하지 마세요.

소설 텍스트:
⟦source_text ▸ 27,065 chars, tagged by stage 1 (narration 언니→C_HANGYEOUL_PRESENT etc.; dialogue untouched)⟧
#1화 한여름과 한겨울

“너 한겨울 아니지.”

심장이 떨어진다는 기분이 이런 것일까.

언젠간 이런 순간이 올지도 모른다고 생각했으면서,

그가 C_HANGYEOUL_PRESENT가 아닌 진짜 나를 알아채 줬으면 좋겠다고 그렇게 생각했으면서도,

생각지 못하게 닥친 순간은 나를 벼랑 끝으로 내몰았다.

“…태욱 씨.”

“확실하게 해. 사람 더 병신 만들지 말고.”

성대를 긁으며 나오는 그의 낮은 목소리는 상처받은 짐승처럼 울부짖고 있었다.

나를 바라보는 그의 눈빛은 꿰뚫을 듯 날카로웠지만, 한편으론 가슴을 저리게 할 정도로 아파 보이기도 했다.

나는 상처받지 않으려 날을 세운 그의 눈을 마주하기 위해 입술을 깨물었다.

“한여름.”

“…….”

“그게 진짜 나예요.”

나를 바라보는 그의 얼굴엔 허망함과 함께 절망감이 어렸다.

아, 어쩌다 우린 여기까지 왔을까.

* * *

5개월 전.

“형부는?”

“일 때문에 홍콩에 잠깐.”

“신혼여행도 취소하고 홍콩? 그럴 거면 그냥 일이랑 결혼하라고 하지 그랬어?”

잔뜩 비아냥이 섞인 대답이 튀어 나갔다.

오늘 결혼한 신부를 버려두고 홍콩으로 출장을 갔다는 남편의 이야기를 하면서도 C_HANGYEOUL_PRESENT는 뭐가 그리도 신이 나는지 헤실헤실 웃고 있었다.

“워낙 바쁘신 분이잖아. 어쩔 수 없지. 곧 있으면 연말이기도 하고…….”

굳어 있는 내 얼굴을 뒤늦게 눈치챈 C_HANGYEOUL_PRESENT가 이리저리 커다란 눈을 굴렸다.

나는 테이블 위에 놓인 냉수를 들이켜며 담담한 척 물었다.

“…홍콩에서 한다는 무슨 시상식인가, 그거 때문에 가는 거야?”

“응, 맞아. 왜 유명한 배우들이랑 아이돌 나오는 시상식 알지? 그런 건데…….”

안 그래도 불같은 성미인 내가 행여나 C_TAEWOOK_PRESENT에 대한 험담을 쏟아낼까 싶었던 C_HANGYEOUL_PRESENT는 그 시상식이 얼마나 중요한지에 대한 일장 연설을 늘어놓았다.

하지만 나긋나긋한 목소리로 상황을 설명해 주는 C_HANGYEOUL_PRESENT의 이야기를 들으면서도 입에선 참지 못한 불만이 튀어나갔다.

“그래도 그렇지 무슨 대표가 그런 곳까지 다 따라가냐?”

“…….”

“아니, 다 집어치우고 대표이기 전에 오늘 결혼한 신랑이잖아. 언니를 데려가는 것도 아니고 왜 자기 혼자 출장을 가냐고!”

좋은 날 화내지 말자며 다짐하던 것이 무색하게 터져 나온 불만에 C_HANGYEOUL_PRESENT는 멋쩍게 웃었다.

감출 수 없는 속상함에 고개를 돌린 내 옆으로 다가와 앉은 C_HANGYEOUL_PRESENT는 어린아이를 달래듯 내 손을 어루만졌다.

“여름이 넌, 대표님이 마음에 안 드는구나?”

“어, 완전 별로야.”

가감 없이 튀어나온 C_TAEWOOK_PRESENT에 대한 평가에 C_HANGYEOUL_PRESENT는 민망한 듯이 웃었다.

기분을 풀라는 듯 손을 매만지는 C_HANGYEOUL_PRESENT의 따뜻한 손길에 얕은 한숨을 내쉬었다.

사실 생각해 보면 C_TAEWOOK
[… 27,685 more chars of the same text …]

위 원칙에 따라 JSON으로 출력하세요.
```
