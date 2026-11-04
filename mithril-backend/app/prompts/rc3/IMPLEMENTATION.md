# 서버 연결 계약과 구현 범위

## 단계 입력과 출력

| TXT | 주요 입력 | 출력 schema |
|---|---|---|
| 01_story_understanding | brief, source_bundle, previous_state | story |
| 02_adaptation_script | brief, StoryPack, editorial_contract, 원문, timing_feedback | adaptation |
| 03_direction | script, render_story(script), brief, StoryPack, 허용 후보 | direction |
| 04_assets | StoryPack, script, direction 초안, 자산 목록, 디자인 재량 | assets |
| 05_storyboard | script, 승인 direction, 승인 실파일 자산, brief, provider_profile | storyboard |
| 06_video_request | 위 입력, make_context 결과, 서버 generation_plan | generation |
| 07_semantic_review | 원작 근거, editorial_contract, script, direction, 조립 요청 | review |
| 08_media_review | 실제 파일·실측 정보·최종 편집 타임라인·승인 입력 | review |

00_common은 각 호출에 한 번만 넣는다. script와 story_view는 같은 데이터다. story_view는 읽기 보조이며 수정 입력으로 받지 않는다. schema는 AI 출력용이며 서버 승인·버전 필드는 모델 출력에 넣지 않는다. 응답 status가 ready여도 서버 검사를 통과하기 전 실행 불가다.

## 서버 소유 데이터

아래는 참조 함수가 사용하는 키다. 서버의 완전한 DB schema나 HTTP API 구현은 제공하지 않는다. 아래 데이터를 모델이 임의 생성하지 못하게 구현하고 모든 외부 입력의 타입과 권한을 서버에서 검증한다.

- editorial_contract: 사용 원작 범위, source/entity/location/event ID 목록, required_events, locked_dialogue(beat_id,text,speaker_ref), allowed_disclosures, reorder_policy, design_policy. 잠금 대사는 최초 ID 배정 후 고정하며 원작 문장과 화자를 근거로 결합한다.
- artifact record: artifact_id, type, content_hash, input_artifact_ids와 input_hashes, status, schema_version, prompt_version, producer/model version. hash는 서버에서 계산한다. 미술 파일에는 실제 file_id, entity/state/style, 승인 상태를 연결한다.
- generation_plan: script_hash, direction_hash, jobs[{job_id, shot_ids, request_duration_sec, reference_ids}]. 이번 route는 한 job당 한 shot. 공급사 API 옵션은 별도 서버 어댑터에서 검증한다. final_timeline은 여기에 넣지 않는다.
- semantic review record: bundle_hash, decision, reviewer_id, evidence_ref, checks{canon,causality,disclosure,dialogue,shortform,direction_alignment}, unresolved_issues. 각 check는 pass/fail/unknown. 검토 대상 bundle에는 해당 단계에서 변경되면 재승인할 데이터를 모두 넣는다. story·script·direction·brief·자산 변경을 누락하지 않는다.
- final timeline: script_hash, clips[{media_id,source_in_frame,source_out_frame,start_frame,end_frame}], dialogue[{beat_id,start_frame,end_frame}], overlays. measured_media_frames와 measured_audio_frames는 실제 파일 측정값이며 LLM 예상값을 사용하지 않는다. 예제는 단일 트랙 정상 속도 편집이고 복합 전환·리타이밍은 별도 구현이다.
- preset selections: preset_id, shot_id, 연기일 때 beat_id 및 actor_ref. 선택은 direction 초안에만 반영한다. 이후 승인 내용 변경은 hash가 달라져 재검토한다. 기존 action_id를 beat_id로 매핑하지 않고 혼용하지 않는다.

## 실행 순서

1. 각 응답 schema 검사. ready/review/blocked 분기. review는 수정 작업 화면으로, blocked는 누락 해결로 보낸다.
2. check_script로 실제 레지스트리와 대조한다. story_view와 screenplay_view를 서버에서 렌더한다.
3. 07_semantic_review와 PD가 근거를 확인한다. review_gate에는 인증된 PD 입력만 전달한다. 함수가 사용자 신원을 인증하지는 않는다.
4. 연출 초안과 자산 요구를 만든다. 자산 ID는 계획 시 예약할 수 있으나 실행 시 실제 파일과 승인 상태를 확인한다. 자산 확정 후 direction의 asset_ids를 연결하고 check_direction을 실행한다.
5. 콘티를 생성·검수하고 asset·direction·script의 현재 승인 묶음을 저장한다. 두 프리셋이 같은 필드에 영향을 주면 초안에서 하나를 선택한다. 승인 후 후보를 덧붙이지 않는다.
6. 외부 음성은 먼저 생성·측정한다. native는 측정값 없이 요청 계획을 작성한다. check_plan으로 길이·지원 조건·참조·버전을 검사한다.
7. make_context로 전체 이야기 문맥, 해당 beats, 앞뒤 상태를 조립한다. 06이 공급사 문장을 쓰면 check_generation_response로 schema와 job_id/shot_ids가 서버 계획과 정확히 같은지 대조한다. 비어 있거나 새 사건을 추가한 문장은 의미 검토로 반려한다. 이 문장 의미 검사는 참조 코드가 자동 보증하지 않는다.
8. API의 실제 옵션·참조 파일·권한·비용을 어댑터에서 재확인하고 작업을 큐에 넣는다. 한 요청의 멱등 키를 저장한다. 시간초과는 공급사 상태 조회 후 재시도해 중복 과금을 막는다.
9. 파일 도착 시 입력 해시를 다시 비교한다. 오래된 결과는 현재 작업을 덮지 않고 stale로 보존한다. 측정 후 final timeline을 편집하고 check_final과 전체 재생 검수를 실행한다.
10. 영향을 받은 노드와 승인만 무효화한다. 무관한 완료 클립을 유지한다. 최종 승인과 운영 전환 결정을 분리한다.

## 자동 검사 밖에 있는 항목

schema/ID 검사로 서사의 사실·감정·재미·시각 일치·실제 글자 부재는 판정하지 못한다. AI 의미 검토도 오류가 가능하다. 검사 결과에 unverified가 있거나 PD의 실제 근거가 없으면 해당 품질을 합격으로 기록하지 않는다. 로컬 fixture의 검토자·provider 값은 전부 합성 데이터이며 실서비스 프로필로 복사하지 않는다.

## 외부 연출 자료

Emotion Direction, Cinematique, AI Camera Movements, Depth of Field Simulator는 후보 발굴 참고 자료다. RC3의 8개 후보는 자체 작성 문장이고 외부 사이트 원문·영상을 수집한 데이터셋이 아니다. 사용권과 실제 API 효과는 검증되지 않았다. 전체 자료를 마스터에 넣거나 모델이 학습됐다고 가정하지 않는다.

## 읽기 화면과 영상 승인

StoryPack의 entities.display_name을 ID→이름으로 만들어 render_story와 render_screenplay의 entity_names 인자에 전달한다. 화면의 표시명 수정이 인물의 식별자 변경을 의미하지 않는다.

영상 승인에는 review_gate의 required_checks를 full_playback, speech, continuity, text, audio로 지정한다. bundle에는 현재 영상 파일·최종 타임라인·기준 대본·글자 정책의 해시를 포함한다. 대본 검토용 승인 레코드로 영상 승인을 대신할 수 없다.
