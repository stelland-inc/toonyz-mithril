# Plain-language copy for the studio workspaces

> 2026-11-18 · branch `integration/rc4-redesign` · owner request: "wording step dan sebagainya tolong lebih dipertimbangkan, karena yang pakai adalah semua user dari beberapa background. jangan pake istilah programmer".

Principles:
- Everyday words, and the production terms creators already use (설정화 / design sheet, 연출 / direction, 컷 / shot).
- No codes on the main surface: no "RC3", no step numbers like 01/02, no token counts, no raw ids.
- Technical details (AI model, prompt versions, timings, tokens) stay available, folded under **Technical details / 기술 정보**.
- Keys are unchanged; only the KO and EN values changed. Other languages keep their current values.

Not changed on purpose:
- The version tag stays "Part 1 · #3" (tests pin the "#n" form).
- New names in a script still show their id, small (requirement #1013: the PD adds that id to the glossary).
- Check codes returned by the server (e.g. `DIALOGUE_SPEAKER_COUNT`) are still shown as sent; a readable sentence for each needs a mapping table (follow-up).

## Stage rail

| Key | Before (KO / EN) | After (KO / EN) |
|---|---|---|
| `mithril_stage_id_converter` | ID 변환기<br>ID Converter | 원작 준비<br>Story setup |
| `mithril_stage_id_converter_desc` | 원문 파일을 불러와 캐릭터 ID가 붙은 스크립트로 변환합니다.<br>Load the source file and convert it into a script with character IDs. | 원작 파일을 올려 등장인물과 장소 이름을 정리합니다.<br>Upload the original story and get the names of its characters and places in order. |
| `mithril_stage_rc3_script_step_desc` | 원작 한 파트에서 RC3 대본을 만들고 승인합니다.<br>Build and approve the RC3 script from one source part. | 원작의 한 파트를 대본으로 만들고, 읽어 본 뒤 승인합니다.<br>Turn one part of the story into a script, read it through, and approve it. |
| `mithril_stage_rc3_sheets` | 캐릭터<br>Character | 캐릭터·배경<br>Characters & Places |
| `mithril_stage_rc3_sheets_desc` | 승인된 대본의 캐릭터·배경 시트를 만들고 그립니다.<br>Create and draw the character and background sheets the approved script needs. | 대본에 나오는 캐릭터·배경·소품의 설정화를 그립니다.<br>Draw the design sheets for the characters, places and props in the script. |
| `mithril_stage_rc3_direction_desc` | 승인된 대본으로 샷별 연출을 만들고 승인합니다.<br>Build and approve the shot direction from the approved script. | 승인한 대본으로 샷마다 카메라·연기·배치를 정하고 승인합니다.<br>Plan every shot (camera, acting and blocking) from the approved script, then approve it. |
| `mithril_stage_rc3_storyboard_desc` | 승인된 연출로 샷별 첫 프레임을 그리고 승인합니다.<br>Draw and approve the first frame of each shot from the approved direction. | 샷마다 첫 장면을 그리고 하나씩 확인해 승인합니다.<br>Draw the opening frame of every shot and approve them one by one. |
| `mithril_stage_rc3_video_desc` | 승인된 스토리보드로 샷별 영상 클립을 만듭니다.<br>Generate one video clip per shot from the approved storyboard. | 승인한 장면을 샷별 짧은 영상으로 만듭니다.<br>Turn each approved frame into a short video clip. |
| `mithril_stage_rc3_final_cut` | 최종 컷<br>Final cut | 최종 편집<br>Final cut |
| `mithril_stage_rc3_final_cut_desc` | 샷별 클립을 이어 붙여 영상 하나로 내보냅니다.<br>Join the shot clips into one finished video and export it. | 클립을 이어 붙이고 다듬어 완성된 회차로 내보냅니다.<br>Put the clips together, trim them, and export the finished episode. |

## Script workspace

| Key | Before (KO / EN) | After (KO / EN) |
|---|---|---|
| `rc3_script_title` | RC3 스크립트<br>RC3 Script | 대본<br>Script |
| `rc3_script_source` | 원문<br>Source | 원작 파트<br>Story part |
| `rc3_script_source_part` | {n}번째 파트<br>Part {n} | 파트 {n}<br>Part {n} |
| `rc3_ws_brief` | 브리프<br>Brief | 대본 설정<br>Script settings |
| `rc3_script_provider` | 모델 제공자<br>Model provider | AI 모델<br>AI model |
| `rc3_script_provider_default` | 프로젝트 설정 따르기<br>Follow project setting | 프로젝트 기본값<br>Project default |
| `rc3_script_purpose` | 목적<br>Purpose | 용도<br>Purpose |
| `rc3_script_target_duration` | 목표 길이(초)<br>Target length (seconds) | 길이(초)<br>Length (seconds) |
| `rc3_script_style` | 화풍<br>Style | 화풍<br>Art style |
| `rc3_script_conditions` | 제작 조건<br>Production conditions | 작성 지침<br>Notes for the writer |
| `rc3_script_conditions_hint` | 반드시 지킬 사건, 숨길 정보, 넣지 말아야 할 내용을 문장으로 적습니다.<br>Write the events to keep, what stays hidden, and what must not be added, as plain sentences. | 꼭 들어갈 사건, 숨길 내용, 넣으면 안 되는 내용을 평범한 문장으로 적어 주세요.<br>In plain sentences: what must happen, what stays secret, and what must not be added. |
| `rc3_script_allow_voiceover_hint` | 이번 회차에서 화면 밖 내레이션(보이스오버) 대사를 쓸 수 있습니다.<br>This run's script may use off-screen narration (voice-over) lines. | 화면 밖에서 들리는 내레이션 대사를 쓸 수 있습니다.<br>The script may use a narrator speaking over the picture. |
| `rc3_script_run` | 실행<br>Run | 대본 쓰기<br>Write script |
| `rc3_script_running` | 실행 중…<br>Running… | 쓰는 중…<br>Writing… |
| `rc3_script_cancel` | 취소<br>Cancel | 중지<br>Stop |
| `rc3_script_runs` | 실행 기록<br>Runs | 버전<br>Versions |
| `rc3_script_no_runs` | 아직 실행 기록이 없습니다.<br>No runs yet. | 아직 대본이 없습니다. ‘대본 쓰기’를 눌러 첫 버전을 만드세요.<br>No script yet. Press Write script to make the first version. |
| `rc3_script_status_ready` | 준비됨<br>Ready | 완료<br>Done |
| `rc3_script_status_running` | 실행 중<br>Running | 작성 중<br>Writing |
| `rc3_script_status_blocked` | 중단됨<br>Blocked | 확인 필요<br>Needs a look |
| `rc3_script_model` | 모델<br>Model | 사용한 AI<br>Made with |
| `rc3_script_view_story` | 줄거리<br>Synopsis | 줄거리<br>Summary |
| `rc3_script_view_screenplay` | 대본 화면<br>Screenplay | 대본 보기<br>Screenplay |
| `rc3_script_edit_tab` | 대본 수정<br>Edit beats | 대사·장면 수정<br>Edit lines |
| `rc3_ws_checks` | 검사<br>Checks | 검토 결과<br>Review |
| `rc3_script_check_clean` | 대본 검사 오류 없음<br>Script check: no errors | 문제 없음<br>No problems found |
| `rc3_script_check_errors` | 대본 검사 오류<br>Script check errors | 고쳐야 할 문제<br>Problems to fix |
| `rc3_script_story_issues` | 원작 이해(01) 문제<br>Story understanding (01) issues | 원작 읽기 메모<br>Notes from reading the story |
| `rc3_script_script_issues` | 각색 대본(02) 문제<br>Adaptation script (02) issues | 대본 메모<br>Notes on the script |
| `rc3_script_calls` | 원본 호출 기록<br>Raw calls | 기술 정보<br>Technical details |
| `rc3_script_call_story` | 01 원작 이해<br>01 Story understanding | 원작 읽기<br>Reading the story |
| `rc3_script_call_script` | 02 각색 대본<br>02 Adaptation script | 대본 작성<br>Script writing |
| `rc3_script_disabled` | 이 환경에서는 RC3를 사용할 수 없습니다.<br>RC3 is not enabled in this environment. | 이 작업 공간은 아직 여기에서 쓸 수 없습니다.<br>This workspace is not available here yet. |
| `rc3_script_no_source` | 사용할 원문이 없습니다. 먼저 스토리 분할이나 원문 업로드를 완료하세요.<br>There is no source text. Finish the story split or the text upload first. | 아직 원작 글이 없습니다. 먼저 ‘원작 준비’ 단계에서 원작을 올려 주세요.<br>There is no story text yet. Upload the story in the Story setup step first. |
| `rc3_script_job_failed` | 작업이 실패했습니다<br>The job failed | 완료하지 못했습니다<br>Could not finish |
| `rc3_script_edit_approve_again` | 이전 버전을 승인했습니다. 수정된 대본을 다시 승인하세요.<br>An earlier version was approved. Approve the edited script again. | 이전 버전을 승인했습니다. 수정한 대본을 다시 승인해 주세요.<br>You approved an earlier version. Approve the edited script again. |
| `rc3_fidelity_title` | 원작 보존 계약 (고정 대사 {lines} · 필수 장면 {moments})<br>Fidelity contract ({lines} locked lines · {moments} required moments) | 원작 지키기 (그대로 둘 대사 {lines} · 꼭 넣을 장면 {moments})<br>Stay true to the original ({lines} lines to keep · {moments} must-have scenes) |
| `rc3_fidelity_hint` | 고정한 대사는 다음 대본에서도 글자 그대로 남아야 하고, 필수 장면은 적어도 한 비트가 인용해야 합니다. 다음 실행과 모든 편집이 이 계약으로 검사됩니다.<br>A locked line must stay word for word in the next script, and a required moment must be cited by at least one beat. The next run and every edit are checked against this contract. | 그대로 둘 대사는 다음 대본에서도 글자 하나 바뀌지 않고, 꼭 넣을 장면은 대본에 반드시 들어갑니다. 대본을 새로 쓰거나 고칠 때마다 이 기준으로 확인합니다.<br>Lines you keep stay word for word in the next script, and must-have scenes always make it in. Every new version and every edit is checked against this. |
| `rc3_fidelity_lines` | 원작의 따옴표 대사<br>Quoted lines of the source | 원작 대사<br>Lines from the original |
| `rc3_fidelity_moments` | 원작 장면 (01 사건)<br>Moments of the source (01 events) | 원작 장면<br>Scenes from the original |
| `rc3_fidelity_save` | 계약 저장<br>Save the contract | 기준 저장<br>Save these |
| `rc3_fidelity_saved` | 저장됨 (버전 {version}). 다음 실행부터 적용됩니다.<br>Saved (version {version}). It applies from the next run. | 저장했습니다. 다음에 대본을 쓸 때부터 적용됩니다.<br>Saved. It applies the next time the script is written. |
| `rc3_fidelity_save_failed` | 계약을 저장하지 못했습니다<br>Could not save the contract | 저장하지 못했습니다<br>Could not save |
| `rc3_fidelity_no_dialogue` | 이 실행에는 대사가 없습니다<br>This run has no dialogue | 이 버전에는 대사가 없습니다<br>This version has no dialogue |
| `rc3_glossary_gaps_title` | 대본에는 있지만 용어집에 없음<br>In the script, not in the glossary | 대본에 새로 나온 이름<br>New names in the script |
| `rc3_glossary_gaps_hint` | 시트는 만들어지지만 용어집 항목은 없습니다.<br>These get sheets but have no glossary entry. | 설정화는 그려지지만 아직 원작 용어집에는 없는 이름입니다.<br>They will get design sheets, but they are not in the story glossary yet. |
| `rc3_approve_reason_placeholder` | 검사 오류를 두고 승인하는 이유 (10자 이상)<br>Why you approve over the check errors (10+ characters) | 문제가 있어도 승인하는 이유 (10자 이상)<br>Why approve despite the problems? (10+ characters) |
| `rc3_auto_start_waits_for_sheets` | 대본을 승인했습니다. 시트가 아직 없어 연출은 시작하지 않았습니다. 캐릭터 단계에서 시트를 그린 뒤 연출을 실행하세요.<br>Script approved. Direction did not start because no sheet is drawn yet: draw the sheets in the Character step, then run direction. | 대본을 승인했습니다. 아직 그린 설정화가 없어 연출은 시작하지 않았습니다. ‘캐릭터·배경’ 단계에서 설정화를 그린 뒤 연출을 시작하세요.<br>Script approved. Direction has not started because no design sheet is drawn yet. Draw the sheets in the Characters & Places step, then start direction. |
| `rc3_ws_more_settings` | —<br>— | 추가 설정<br>More settings |

## Characters & Places workspace

| Key | Before (KO / EN) | After (KO / EN) |
|---|---|---|
| `rc3_sheets_title` | 캐릭터<br>Character | 캐릭터·배경<br>Characters & Places |
| `rc3_sheets_backgrounds` | 배경<br>Backgrounds | 배경<br>Places |
| `rc3_sheets_items` | 아이템<br>Items | 소품<br>Props |
| `rc3_sheets_create` | 항목 만들기<br>Create entries | 설정화 준비<br>Prepare sheets |
| `rc3_sheets_creating` | 만드는 중…<br>Creating… | 준비 중…<br>Preparing… |
| `rc3_sheets_drawn_count` | {total}개 중 {drawn}개 그림<br>{drawn} of {total} drawn | {total}개 중 {drawn}개 완성<br>{drawn} of {total} drawn |
| `rc3_sheets_no_entry` | 항목 없음<br>No entry yet | 준비 전<br>Not prepared yet |
| `rc3_sheets_drawn` | 그림<br>Drawn | 완성<br>Drawn |
| `rc3_sheets_intro` | 연출은 시작하는 시점의 시트를 그대로 가져갑니다. 시트를 바꾸면 연출을 다시 실행하세요. 시트가 없어도 연출은 진행됩니다. 샷에 자동으로 연결되지 않은 아이템도 여기서 그려 두면 연출에서 샷별로 직접 추가할 수 있습니다.<br>Direction takes the sheets as they are when it starts. If you change a sheet later | 연출은 시작하는 순간의 설정화를 사용합니다. 나중에 설정화를 바꾸면 연출을 다시 실행해 주세요. 설정화가 없어도 연출은 진행됩니다. 장면에 자동으로 붙지 않는 소품도 여기서 그려 두면 연출에서 샷마다 직접 넣을 수 있습니다.<br>Direction uses the sheets as they are when it starts, so if you change one later, run direction again. Direction can also start without sheets. Props drawn here can be added to single shots in Direction, even when they are not picked up automatically. |
| `rc3_sheets_edit` | 편집<br>Edit | 설정 수정<br>Edit details |
| `rc3_sheets_prompt` | 그림 프롬프트<br>Image prompt | 그림 지시문<br>Drawing instructions |
| `rc3_sheets_prompt_hint` | 다음에 그릴 때 이 프롬프트를 그대로 보냅니다. 한국어로 써도 영어로 저장됩니다.<br>The next draw sends this prompt as written. Korean is saved as English. | 다음에 그릴 때 이 지시문을 그대로 사용합니다. 한국어로 써도 영어로 바꿔 저장합니다.<br>The next drawing follows these instructions exactly. Korean is saved in English. |
| `rc3_sheets_prompt_edited` | 직접 고친 프롬프트<br>Edited prompt | 직접 고친 지시문<br>Edited instructions |
| `rc3_sheets_prompt_older` | 이 프롬프트는 설명을 바꾸기 전에 쓴 것입니다.<br>This prompt was written before the description changed. | 이 지시문은 설명을 바꾸기 전에 쓴 것입니다.<br>These instructions were written before the description changed. |
| `rc3_sheets_prompt_rebuild` | 설명으로 다시 만들기<br>Rebuild from description | 설명으로 다시 만들기<br>Rebuild from the description |
| `rc3_sheets_description_hint` | 연출이 이 설명을 그대로 읽습니다.<br>Direction reads this text as written. | 연출이 이 설명을 그대로 사용합니다.<br>Direction uses this description as written. |
| `rc3_sheets_not_in_glossary` | 용어집에 없음<br>Not in glossary | 새 이름<br>New name |
| `rc3_sheets_not_in_glossary_hint` | 대본이 이 항목을 사용하지만 용어집에 항목이 없습니다. IdConverter의 용어집에 추가하거나 여기서 시트를 그리세요.<br>The script uses this, but the glossary has no entry. Add it to the glossary in IdConverter, or draw its sheet here. | 대본에는 나오지만 원작 용어집에는 없는 이름입니다. ‘원작 준비’에서 용어집에 추가하거나, 여기서 바로 설정화를 그리세요.<br>The script uses this name, but it is not in the story glossary. Add it in Story setup, or simply draw its sheet here. |
| `rc3_sheets_history_title` | 이전 시트 ({n})<br>Earlier sheets ({n}) | 이전 버전 ({n})<br>Earlier versions ({n}) |
| `rc3_sheets_history_use` | 이 시트 사용<br>Use this sheet | 이 버전 사용<br>Use this version |
| `rc3_sheets_history_before_kept` | 기록을 남기기 전에 그린 시트입니다.<br>Drawn before history was kept. | 버전을 남기기 전에 그린 그림입니다.<br>Drawn before versions were kept. |
| `rc3_sheets_history_current_older_text` | 지금 시트는 이전 설명으로 그린 것입니다. 연출은 지금 설명을 읽습니다.<br>The current sheet was drawn from an older description. Direction reads the current one. | 지금 설정화는 이전 설명으로 그린 것입니다. 연출은 지금 설명을 사용합니다.<br>This sheet was drawn from an older description. Direction uses the current one. |
| `rc3_sheets_history_older_text` | 이전 설명으로 그린 시트입니다.<br>Drawn from an older description. | 이전 설명으로 그린 버전입니다.<br>Drawn from an older description. |
| `rc3_sheets_empty` | 이 대본에는 캐릭터, 장소, 아이템이 없습니다.<br>This script names no characters, places or items. | 이 대본에는 캐릭터, 장소, 소품이 없습니다.<br>This script has no characters, places or props. |
| `rc3_sheets_use_existing` | 기존 시트 사용:<br>Use an existing sheet: | 이전에 그린 설정화 사용:<br>Use a sheet drawn earlier: |
| `rc3_sheets_references_hint` | 올린 이미지를 보고 시트를 그립니다.<br>The sheet is drawn from these images. | 올린 이미지를 참고해서 설정화를 그립니다.<br>The sheet is drawn from these images. |
| `rc3_series_join` | 이 화의 ID {ids}개 중 {recurring}개가 시리즈의 다른 화에도 나오고, 그중 {withSheet}개는 그곳에 시트가 있습니다. 다시 그리지 않고 쓸 수 있는 시트: {offers}개<br>{recurring} of this episode's {ids} IDs also appear in other episodes of the series, and {withSheet} of them have a sheet there. Sheets you can use without a redraw: {offers} | 이 작품의 이름 {ids}개 중 {recurring}개가 시리즈의 다른 작품에도 나오고, 그중 {withSheet}개는 이미 설정화가 있습니다. 다시 그리지 않고 쓸 수 있는 설정화: {offers}개<br>{recurring} of the {ids} names in this project also appear in other projects of the series, and {withSheet} of them already have a sheet. Sheets you can reuse without drawing again: {offers} |
| `rc3_series_sheet_from` | {episode}화에서 그린 시트가 있습니다<br>Episode {episode} drew a sheet for this | 시리즈의 다른 작품에서 그린 설정화가 있습니다<br>Another project in the series has a sheet for this |
| `rc3_series_sheet_use` | 시리즈 시트 사용 ({episode}화)<br>Use series sheet (ep. {episode}) | 다른 작품의 설정화 사용<br>Use the other project's sheet |
| `rc3_language_flag` | 프롬프트에 한국어 포함 ({percent}%)<br>Korean in prompt ({percent}%) | 지시문에 한국어 포함 ({percent}%)<br>Korean in the instructions ({percent}%) |
| `rc3_language_flag_hint` | 이미지·영상 모델로 보낸 텍스트에 한국어가 섞여 있습니다. 경고일 뿐 생성은 막지 않습니다.<br>The text sent to the image or video model contains Korean. This is a warning only; nothing was blocked. | 그림·영상 AI에 보내는 글에 한국어가 섞여 있습니다. 알림일 뿐 생성을 막지는 않습니다.<br>The text sent to the image or video AI contains Korean. This is only a note; nothing is blocked. |
| `rc3_language_flag_sheet_hint` | 다음 그림에 쓸 프롬프트에 한국어가 섞여 있습니다. 경고일 뿐 생성은 막지 않습니다.<br>The prompt the next draw sends contains Korean. This is a warning only; nothing is blocked. | 다음 그림 지시문에 한국어가 섞여 있습니다. 알림일 뿐 그리기를 막지는 않습니다.<br>The next drawing instructions contain Korean. This is only a note; drawing still works. |
| `propdesigner_style_profile` | 스타일 프로필<br>Style Profile | 화풍 기준<br>Art style |
| `propdesigner_style_profile_hint` | 프로젝트의 비주얼 스타일을 정의하는 레퍼런스 이미지를 2~4장 업로드하세요. 이 앵커는 모든 프롭 생성에 앞서 전달되며 생성 후 점수 평가 기준으로도 사용됩니다.<br>Upload 2–4 reference images that define the project's visual style. These anchors are prepended to every prop generation and scored against after generation. | 프로젝트의 화풍을 보여 주는 참고 이미지를 2~4장 올려 주세요. 모든 그림이 이 이미지를 기준으로 그려지고 평가됩니다.<br>Upload 2–4 images that show the project's art style. Every drawing follows them and is checked against them. |
| `propdesigner_add_anchor_image` | 앵커 이미지 추가<br>Add anchor image | 기준 이미지 추가<br>Add a reference image |
| `propdesigner_remove_anchor` | 앵커 제거<br>Remove anchor | 기준 이미지 삭제<br>Remove image |
| `propdesigner_anchor_alt_prefix` | 앵커 <br>Anchor  | 기준 이미지 <br>Reference  |
| `propdesigner_anchor_count_suffix` | 개 앵커<br> anchors | 장<br> images |
| `propdesigner_style_rules` | 스타일 규칙<br>Style Rules | 화풍 규칙<br>Style rules |

M1 U6 (condition C7, 2026-11-26): for Step 3 an episode is a project, so this workspace says 작품 / project, never 회차 / episode. The series offer names the other project only as "다른 작품 / another project in the series" (no name, no number) and no longer shows that project's internal IDs. The three `rc3_series_*` rows above carry the U6 values.


## Direction workspace

| Key | Before (KO / EN) | After (KO / EN) |
|---|---|---|
| `rc3_direction_title` | 연출(03)<br>Direction (03) | 연출 버전<br>Direction versions |
| `rc3_direction_list` | 연출 기록<br>Directions | 버전<br>Versions |
| `rc3_direction_run` | 연출 실행<br>Run direction | 연출 만들기<br>Plan the shots |
| `rc3_direction_running` | 실행 중…<br>Running… | 만드는 중…<br>Planning… |
| `rc3_direction_cancel` | 취소<br>Cancel | 중지<br>Stop |
| `rc3_direction_none` | 아직 연출 기록이 없습니다.<br>No directions yet. | 아직 연출이 없습니다. ‘연출 만들기’를 눌러 샷마다 계획을 세우세요.<br>No direction yet. Press Plan the shots to plan every shot. |
| `rc3_direction_call` | 03 연출<br>03 Direction | 연출 계획<br>Shot planning |
| `rc3_direction_check_clean` | 연출 검사 오류 없음<br>Direction check: no errors | 연출에 문제 없음<br>No problems in the direction |
| `rc3_direction_check_errors` | 연출 검사 오류<br>Direction check errors | 고쳐야 할 연출 문제<br>Direction problems to fix |
| `rc3_direction_issues` | 연출(03) 문제<br>Direction (03) issues | 연출 메모<br>Notes on the direction |
| `rc3_direction_status_ready` | 준비됨<br>Ready | 완료<br>Done |
| `rc3_direction_status_running` | 실행 중<br>Running | 만드는 중<br>Planning |
| `rc3_direction_status_blocked` | 중단됨<br>Blocked | 확인 필요<br>Needs a look |
| `rc3_direction_status_review` | 검토 필요<br>Needs review | 검토 필요<br>Needs your review |
| `rc3_direction_shot_beats` | 담당 비트<br>Beats covered | 이 샷의 대사·지문<br>Lines in this shot |
| `rc3_direction_shot_purpose` | 목적<br>Purpose | 의도<br>Intent |
| `rc3_direction_shot_states` | 시작 상태 → 끝 상태<br>Entry state → exit state | 시작 → 끝<br>Starts → ends |
| `rc3_direction_shot_audio` | 소리 의도<br>Audio intent | 소리<br>Sound |
| `rc3_direction_shot_assets` | 연결된 시트<br>Linked sheets | 나오는 캐릭터·배경<br>Who and where |
| `rc3_direction_shot_no_assets` | 연결된 시트 없음<br>No linked sheets | 연결된 설정화 없음<br>No design sheets linked |
| `rc3_direction_shot_scene` | 장면<br>Scene | 장면<br>Scene |
| `rc3_shot_label` | —<br>— | 씬 {scene} · 샷 {shot}<br>Scene {scene} · Shot {shot} |
| `rc3_scene_label` | —<br>— | {scene}번 · {name}<br>{scene} · {name} |
| `rc3_direction_edits_title` | —<br>— | 수정 내역<br>Your edits |
| `rc3_direction_edit_intro` | 샷 단위로 문구, 연기 지시, 사용할 시트를 고칠 수 있습니다. 수정하면 승인이 풀리고, 이전 스토리보드는 낡은 것으로 표시됩니다.<br>Fix a shot's wording, acting instructions and sheets. Editing clears the approval and marks earlier storyboards stale. | 샷마다 문구, 연기 지시, 쓸 설정화를 고칠 수 있습니다. 고치면 승인이 풀리고, 이전 스토리보드는 오래된 것으로 표시됩니다.<br>You can fix each shot's wording, acting notes and design sheets. Editing removes the approval and marks earlier storyboards as out of date. |
| `rc3_direction_edit_original` | 원래 모델 연출 보기<br>Show the model's original | AI가 만든 원래 연출 보기<br>Show the AI's original |
| `rc3_direction_edit_reset_all` | 전체 되돌리기<br>Reset the whole direction | 수정 전체 되돌리기<br>Undo all edits |
| `rc3_direction_edit_reset_all_confirm` | 모든 수정을 버리고 모델이 만든 연출로 되돌릴까요?<br>Discard every edit and go back to the direction the model made? | 모든 수정을 버리고 AI가 만든 연출로 되돌릴까요?<br>Discard every edit and go back to the direction the AI made? |
| `rc3_direction_edit_reset_shot` | 이 샷 되돌리기<br>Reset this shot | 이 샷 되돌리기<br>Undo edits to this shot |
| `rc3_direction_edit_error_no_model_direction` | 되돌릴 모델 원본이 없습니다.<br>There is no model direction to reset to. | AI가 만든 원본이 없어 되돌릴 수 없습니다.<br>There is no AI original to go back to. |
| `rc3_direction_edit_error_sheets_changed` | 이 연출을 만든 뒤 시트가 바뀌어 수정할 수 없습니다. 연출을 다시 실행하세요.<br>A sheet changed after this direction was made and it cannot be edited. Run direction again. | 이 연출을 만든 뒤 설정화가 바뀌어 고칠 수 없습니다. 연출을 다시 만드세요.<br>A design sheet changed after this direction was made, so it cannot be edited. Plan the shots again. |
| `rc3_direction_edit_error_asset_unknown` | 연결할 수 없는 시트입니다.<br>That sheet cannot be linked. | 연결할 수 없는 설정화입니다.<br>That design sheet cannot be linked. |
| `rc3_direction_edit_error_direction_not_editable` | 준비되고 검사를 통과한 연출만 수정할 수 있습니다.<br>Only a ready direction that passed its checks can be edited. | 완료되고 문제가 없는 연출만 고칠 수 있습니다.<br>Only a finished direction with no problems can be edited. |
| `rc3_direction_edit_error_check_failed` | 수정한 연출이 검사를 통과하지 못했습니다. 저장되지 않았습니다.<br>The edited direction failed its checks and was not saved. | 고친 연출에 문제가 있어 저장하지 않았습니다.<br>The edited direction has problems and was not saved. |
| `rc3_direction_edit_error_acting_locked` | 연기 항목은 지시 문구만 바꿀 수 있습니다.<br>Only an acting instruction can change, not who or which beat. | 연기 항목은 지시 문구만 바꿀 수 있습니다.<br>Only the acting note can change, not who acts or on which line. |
| `rc3_direction_edit_log_assets` | {name}: {shot} 시트 수정<br>{name} changed the sheets of {shot} | {name}: {shot} 설정화 수정<br>{name} changed the design sheets of {shot} |
| `rc3_direction_edit_log_reset_all` | {name}: 전체 되돌림<br>{name} reset the whole direction | {name}: 수정 전체 되돌림<br>{name} undid all edits |
| `rc3_direction_edit_log_reset_shot` | {name}: {shot} 되돌림<br>{name} reset {shot} | {name}: {shot} 되돌림<br>{name} undid the edits to {shot} |
| `rc3_direction_missing` | 시트가 없는 항목<br>Without a sheet | 설정화가 없는 이름<br>Names without a design sheet |
| `rc3_direction_missing_characters` | 인물<br>Characters | 캐릭터<br>Characters |
| `rc3_direction_missing_items` | 아이템<br>Items | 소품<br>Props |
| `rc3_direction_unused` | 쓰지 않은 배경 시트<br>Unused background sheets | 쓰지 않은 배경 설정화<br>Place sheets not used |
| `rc3_direction_unlinked` | 장소와 연결되지 않은 배경<br>Backgrounds not linked to a place | 장소와 연결되지 않은 배경 설정화<br>Place sheets not tied to a place |
| `rc3_direction_sheets_changed` | 이 연출을 만든 뒤 시트가 바뀌었습니다: {labels}<br>Sheets changed since this direction was made: {labels} | 이 연출을 만든 뒤 바뀐 설정화: {labels}<br>Design sheets changed since this direction was made: {labels} |
| `rc3_direction_sheets_changed_short` | 시트가 바뀜<br>Sheets changed | 설정화가 바뀜<br>Sheets changed |
| `rc3_direction_framing_warning` | 한 샷 안에 컷이나 두 번째 프레이밍이 남아 있습니다. 샷을 나누지 않으면 클립 안에서 화면이 끊깁니다: {shots}<br>These shots still describe a cut or a second framing. Unless they are split, the clip cuts inside: {shots} | 한 샷 안에 컷이나 두 번째 구도가 남아 있습니다. 샷을 나누지 않으면 클립 안에서 화면이 끊깁니다: {shots}<br>These shots still describe a cut or a second framing. Unless they are split, the clip jumps in the middle: {shots} |
| `rc3_script_edit_direction_stale` | 낡음 · 대본이 바뀜<br>Stale, script changed | 오래됨 · 대본이 바뀜<br>Out of date: the script changed |
| `rc3_staging_title` | 스테이징(장면 상태)<br>Staging (scene state) | 배치와 장면 상태<br>Blocking and scene state |
| `rc3_staging_stale` | 이전 연출로 만든 스테이징입니다. 연출을 다시 실행하기 전까지 프레임과 클립에는 쓰이지 않습니다.<br>Made for an earlier version of this direction. Frames and clips get no staging until direction runs again. | 이전 연출 버전으로 만든 배치입니다. 연출을 다시 만들기 전까지 장면과 클립에는 쓰이지 않습니다.<br>Made for an earlier version of this direction. Frames and clips will not use it until the shots are planned again. |
| `rc3_staging_failed` | 이 장면의 스테이징에 실패했습니다: {error}<br>Staging failed for this scene: {error} | 이 장면의 배치를 만들지 못했습니다: {error}<br>Could not block this scene: {error} |
| `rc3_staging_ledger_conflicts` | 시리즈 원장과 다른 점 (확인 필요)<br>Differs from the series ledger (check) | 시리즈 기록과 다른 점 (확인 필요)<br>Differs from the series record (please check) |
| `rc3_staging_ledger_shadow` | 시리즈 신원 기준으로 확인한 결과 (비교용)<br>Checked by series identity (for comparison) | 시리즈 기록 기준으로 확인한 결과 (비교용)<br>Checked against the series record (for comparison) |
| `rc3_staging_ability_checks` | 능력 확인 (확인 필요)<br>Ability checks (check) | 능력 확인 (확인 필요)<br>Ability checks (please check) |
| `rc3_staging_relationship_checks` | 호칭 확인 (확인 필요)<br>Address checks (check) | 호칭 확인 (확인 필요)<br>How characters address each other (please check) |
| `rc3_staging_timeline_checks` | 타임라인 확인 (확인 필요)<br>Timeline checks (check) | 시간 흐름 확인 (확인 필요)<br>Timeline checks (please check) |
| `rc3_staging_world_checks` | 연속성 확인 (모든 장면, 확인 필요)<br>Continuity checks (every scene; check) | 연속성 확인 (모든 장면, 확인 필요)<br>Continuity checks (every scene, please check) |
| `rc3_staging_repaired` | 한 번 수정됨<br>repaired once | 한 번 자동으로 고침<br>fixed once automatically |
| `rc3_state_sheets_title` | 상태 시트 (지속되는 상태)<br>State sheets (lasting states) | 상태 설정화 (계속 남는 변화)<br>State sheets (lasting changes) |
| `rc3_state_sheets_note` | 이 연출의 샷에 보이는 지속 상태입니다. 상태 시트를 그리면(유료 이미지 편집 1회) 승인한 것만 키프레임과 클립에 쓰입니다. 없으면 기본 시트와 상태 설명이 쓰입니다.<br>The lasting states this direction's shots show. A state sheet (one paid image edit) is used in keyframes and clips once you approve it; without one, the identity sheet and a text note are used. | 이 연출의 샷에 계속 보이는 변화(다친 곳, 바뀐 옷 등)입니다. 상태 설정화를 그리면(유료 이미지 편집 1회) 승인한 것만 장면과 클립에 쓰입니다. 없으면 기본 설정화와 설명이 쓰입니다.<br>Lasting changes the shots show (an injury, a change of clothes…). A state sheet (one paid image edit) is used in frames and clips once you approve it; without one, the main design sheet and a text note are used. |
| `rc3_state_sheet_draft` | 검토 대기<br>draft | 검토 대기<br>waiting for review |
| `rc3_state_sheet_stale` | 기본 시트가 바뀌어 쓰이지 않음<br>base sheet changed; not used | 기본 설정화가 바뀌어 쓰이지 않음<br>main sheet changed; not used |
| `rc3_state_sheet_draw_failed` | 상태 시트를 그리지 못했습니다.<br>Could not draw the state sheet. | 상태 설정화를 그리지 못했습니다.<br>Could not draw the state sheet. |
| `rc3_state_sheet_load_failed` | 상태 시트를 불러오지 못했습니다.<br>Could not load the state sheets. | 상태 설정화를 불러오지 못했습니다.<br>Could not load the state sheets. |
| `rc3_review_continue_hint` | 모델이 검토를 요청했습니다. 이슈를 확인했고 다시 실행할 필요가 없다면 사유를 남기고 계속하세요. 사유는 기록됩니다.<br>The model asked for a review. If you checked the issues and no rerun is needed, continue with a reason. The reason is recorded. | AI가 검토를 요청했습니다. 메모를 확인했고 다시 만들 필요가 없다면 이유를 남기고 계속하세요. 이유는 기록됩니다.<br>The AI asked for a review. If you checked the notes and nothing needs to be made again, give a reason and continue. The reason is recorded. |
| `rc3_review_override_off` | 모델 검토가 수정을 요청했습니다. 이 단계를 다시 실행하거나 관리자에게 사유와 함께 계속하기를 켜 달라고 요청하세요.<br>The model's review asked for changes. Run this step again | AI 검토가 수정을 요청했습니다. 이 단계를 다시 실행하거나, 관리자에게 이유를 남기고 계속할 수 있게 해 달라고 요청하세요.<br>The AI's review asked for changes. Run this step again, or ask an admin to allow continuing with a reason. |
| `rc3_review_fix_errors_first` | 검사 오류 {n}개를 먼저 고치세요. 검사 오류가 있으면 검토를 넘어갈 수 없습니다.<br>Fix {n} check error(s) first; a review can't be continued over them. | 먼저 문제 {n}개를 고치세요. 문제가 남아 있으면 검토를 넘어갈 수 없습니다.<br>Fix the {n} problem(s) first; you cannot continue past a review while they remain. |

## Storyboard workspace

| Key | Before (KO / EN) | After (KO / EN) |
|---|---|---|
| `rc3_storyboard_title` | 스토리보드(05)<br>Storyboard (05) | 스토리보드 버전<br>Storyboard versions |
| `rc3_storyboard_list` | 스토리보드 기록<br>Storyboards | 버전<br>Versions |
| `rc3_storyboard_run` | 스토리보드 실행<br>Run storyboard | 스토리보드 만들기<br>Make the storyboard |
| `rc3_storyboard_running` | 실행 중…<br>Running… | 만드는 중…<br>Making… |
| `rc3_storyboard_cancel` | 취소<br>Cancel | 중지<br>Stop |
| `rc3_storyboard_none` | 아직 스토리보드 기록이 없습니다.<br>No storyboards yet. | 아직 스토리보드가 없습니다. ‘스토리보드 만들기’를 눌러 샷마다 첫 장면을 그리세요.<br>No storyboard yet. Press Make the storyboard to draw the opening frame of every shot. |
| `rc3_storyboard_call` | 05 스토리보드<br>05 Storyboard | 스토리보드 계획<br>Storyboard planning |
| `rc3_storyboard_check_clean` | 프레임 검사 오류 없음<br>Frame check: no errors | 그림에 문제 없음<br>No problems in the frames |
| `rc3_storyboard_check_errors` | 프레임 검사 오류<br>Frame check errors | 고쳐야 할 그림 문제<br>Frame problems to fix |
| `rc3_storyboard_issues` | 스토리보드(05) 문제<br>Storyboard (05) issues | 스토리보드 메모<br>Notes on the storyboard |
| `rc3_storyboard_status_ready` | 준비됨<br>Ready | 완성<br>Complete |
| `rc3_storyboard_status_running` | 실행 중<br>Running | 만드는 중<br>Making |
| `rc3_storyboard_status_blocked` | 중단됨<br>Blocked | 확인 필요<br>Needs a look |
| `rc3_storyboard_status_review` | 검토 필요<br>Needs review | 검토 필요<br>Needs your review |
| `rc3_storyboard_frames` | 첫 프레임<br>First frames | 샷별 첫 장면<br>Opening frames |
| `rc3_storyboard_frame_beats` | 담당 비트<br>Beats covered | 이 샷의 대사·지문<br>Lines in this shot |
| `rc3_storyboard_frame_start_state` | 시작 상태<br>Start state | 시작 장면<br>Opening moment |
| `rc3_storyboard_frame_instruction` | 시각 지시<br>Visual instruction | 그림 지시<br>Drawing note |
| `rc3_storyboard_frame_sheets` | 사용한 시트<br>Sheets used | 쓴 설정화<br>Design sheets used |
| `rc3_storyboard_frame_no_sheets` | 사용한 시트 없음<br>No sheets used | 쓴 설정화 없음<br>No design sheets used |
| `rc3_storyboard_frame_no_sheet` | 시트 없음: {id}<br>no sheet: {id} | 설정화 없음: {id}<br>No sheet: {id} |
| `rc3_storyboard_frame_status_queued` | 대기 중<br>Queued | 차례 기다리는 중<br>Waiting |
| `rc3_storyboard_approved` | 스토리보드 승인됨<br>Storyboard approved | 모든 장면 승인됨<br>Every frame approved |
| `rc3_storyboard_style` | 스타일<br>Style | 화풍<br>Art style |
| `rc3_storyboard_source_brief` | 브리프<br>Brief | 대본 설정<br>Script settings |
| `rc3_storyboard_auto_redrawn` | 계획 점검 실패로 한 번 자동으로 다시 그림: {fix}<br>Redrawn once by the plan check: {fix} | 점검 결과에 맞춰 한 번 자동으로 다시 그림: {fix}<br>Redrawn once automatically after the check: {fix} |
| `rc3_visual_qa_ok` | 계획 점검: {asked}개 중 {passed}개 통과, 판단 불가 {unsure}개<br>Plan check: {passed} of {asked} passed, {unsure} unsure | 그림 점검: {asked}개 중 {passed}개 통과, 판단 불가 {unsure}개<br>Picture check: {passed} of {asked} passed, {unsure} unsure |
| `rc3_visual_qa_issues` | 계획 점검: 불일치 {n}건 (경고만)<br>Plan check: {n} mismatches (warning only) | 그림 점검: 다른 점 {n}건 (알림만)<br>Picture check: {n} differences (note only) |
| `rc3_visual_qa_not_run` | 계획 점검을 실행하지 못함: {error}<br>Plan check did not run: {error} | 그림 점검을 하지 못함: {error}<br>Picture check did not run: {error} |
| `rc3_storyboard_edit_intro` | 프레임 단위로 시작 상태와 시각 지시를 고칠 수 있습니다. 고친 프레임은 승인이 풀리고 다시 그려야 하며, 영상 계획은 낡은 것으로 표시됩니다.<br>Fix a frame's start state and visual instruction. An edited frame loses its approval and must be redrawn, and any video plan is marked stale. | 장면마다 시작 장면과 그림 지시를 고칠 수 있습니다. 고친 장면은 승인이 풀리고 다시 그려야 하며, 영상 계획은 오래된 것으로 표시됩니다.<br>You can fix each frame's opening moment and drawing note. An edited frame loses its approval and must be redrawn, and any video plan is marked out of date. |
| `rc3_storyboard_edit_original` | 원래 모델 문구 보기<br>Show the model's original | AI가 만든 원래 문구 보기<br>Show the AI's original |
| `rc3_storyboard_edit_reset_all` | 전체 되돌리기<br>Reset the whole storyboard | 수정 전체 되돌리기<br>Undo all edits |
| `rc3_storyboard_edit_reset_all_confirm` | 모든 수정을 버리고 모델이 만든 스토리보드로 되돌릴까요?<br>Discard every edit and go back to the storyboard the model made? | 모든 수정을 버리고 AI가 만든 스토리보드로 되돌릴까요?<br>Discard every edit and go back to the storyboard the AI made? |
| `rc3_storyboard_edit_reset_frame` | 이 프레임 되돌리기<br>Reset this frame | 이 장면 되돌리기<br>Undo edits to this frame |
| `rc3_storyboard_edit_log_reset_all` | {name}: 전체 되돌림<br>{name} reset the whole storyboard | {name}: 수정 전체 되돌림<br>{name} undid all edits |
| `rc3_storyboard_edit_log_reset_shot` | {name}: {shot} 되돌림<br>{name} reset {shot} | {name}: {shot} 되돌림<br>{name} undid the edits to {shot} |
| `rc3_storyboard_edit_error_no_model_storyboard` | 되돌릴 모델 원본이 없습니다.<br>There is no model storyboard to reset to. | AI가 만든 원본이 없어 되돌릴 수 없습니다.<br>There is no AI original to go back to. |
| `rc3_storyboard_edit_error_sheets_changed` | 연출을 만든 뒤 시트가 바뀌어 수정할 수 없습니다. 연출을 다시 실행하세요.<br>A sheet changed after the direction was made and this cannot be edited. Run direction again. | 연출을 만든 뒤 설정화가 바뀌어 고칠 수 없습니다. 연출을 다시 만드세요.<br>A design sheet changed after the direction was made, so this cannot be edited. Plan the shots again. |
| `rc3_storyboard_edit_error_storyboard_not_editable` | 준비되고 검사를 통과한 스토리보드만 수정할 수 있습니다.<br>Only a ready storyboard that passed its checks can be edited. | 완성되고 문제가 없는 스토리보드만 고칠 수 있습니다.<br>Only a complete storyboard with no problems can be edited. |
| `rc3_storyboard_edit_error_check_failed` | 수정한 스토리보드가 검사를 통과하지 못했습니다. 저장되지 않았습니다.<br>The edited storyboard failed its checks and was not saved. | 고친 스토리보드에 문제가 있어 저장하지 않았습니다.<br>The edited storyboard has problems and was not saved. |
| `rc3_frame_restore_error_sheets_changed` | 연출을 만든 뒤 시트가 바뀌어 사용할 수 없습니다. 연출을 다시 실행하세요.<br>A sheet changed after the direction was made. Run direction again. | 연출을 만든 뒤 설정화가 바뀌어 쓸 수 없습니다. 연출을 다시 만드세요.<br>A design sheet changed after the direction was made. Plan the shots again. |
| `rc3_frame_restore_error_script_changed` | 연출을 만든 뒤 대본이 바뀌어 사용할 수 없습니다. 연출을 다시 실행하세요.<br>The script changed after the direction was made. Run direction again. | 연출을 만든 뒤 대본이 바뀌어 쓸 수 없습니다. 연출을 다시 만드세요.<br>The script changed after the direction was made. Plan the shots again. |
| `rc3_frame_restore_error_storyboard_not_ready` | 스토리보드가 준비되지 않았거나 검사를 통과하지 못했습니다.<br>The storyboard is not ready or failed its checks. | 스토리보드가 아직 완성되지 않았거나 문제가 있습니다.<br>The storyboard is not complete yet or has problems. |
| `rc3_direction_edit_storyboard_stale` | 낡음 · 연출이 바뀜<br>Stale, direction changed | 오래됨 · 연출이 바뀜<br>Out of date: the direction changed |
| `rc3_direction_edit_storyboard_stale_note` | 이 스토리보드는 수정 전 연출로 만들어졌습니다. 프레임 그리기와 영상 만들기는 새 스토리보드에서 하세요.<br>This storyboard was made from the direction before the edit. Draw frames and make video from a new storyboard. | 이 스토리보드는 고치기 전의 연출로 만들었습니다. 장면 그리기와 영상 만들기는 새 스토리보드에서 하세요.<br>This storyboard was made from the direction before it was edited. Draw frames and make video from a new storyboard. |
| `rc3_step_approve_direction_first` | 먼저 연출을 승인하세요.<br>Approve a direction first. | 먼저 연출을 승인해 주세요.<br>Approve a direction first. |
| `rc3_approve_and_build_plan` | 승인하고 영상 계획 만들기 (한도 ${cap})<br>Approve and build plan (${cap} cap) | 승인하고 영상 계획 만들기 (최대 ${cap})<br>Approve and plan the video (up to ${cap}) |
| `rc3_approve_and_make_storyboard` | 승인하고 스토리보드 만들기<br>Approve and make storyboard | 승인하고 스토리보드 만들기<br>Approve and make the storyboard |
| `rc3_storyboard_count_total` | —<br>— | 샷 {n}개<br>{n} shots |
| `rc3_storyboard_count_approved` | —<br>— | 승인 {n}<br>{n} approved |
| `rc3_storyboard_count_review` | —<br>— | 확인 필요 {n}<br>{n} to check |
| `rc3_storyboard_count_failed` | —<br>— | 실패 {n}<br>{n} failed |
| `rc3_storyboard_count_busy` | —<br>— | 그리는 중 {n}<br>{n} drawing |
| `rc3_storyboard_state_approved` | —<br>— | 승인됨<br>Approved |
| `rc3_storyboard_state_review` | —<br>— | 확인 필요<br>Needs a check |
| `rc3_storyboard_state_failed` | —<br>— | 실패<br>Failed |
| `rc3_storyboard_state_drawing` | —<br>— | 그리는 중<br>Drawing |
| `rc3_storyboard_state_waiting` | —<br>— | 대기 중<br>Waiting |

## Video workspace

| Key | Before (KO / EN) | After (KO / EN) |
|---|---|---|
| `rc3_video_title` | 영상(06·클립)<br>Video (06 + clips) | 영상 계획<br>Video plans |
| `rc3_video_list` | 영상 계획 목록<br>Video plans | 버전<br>Versions |
| `rc3_video_build` | 영상 계획 만들기<br>Build plan | 영상 계획 만들기<br>Plan the video |
| `rc3_video_building` | 계획 만드는 중…<br>Building… | 계획 세우는 중…<br>Planning… |
| `rc3_video_cancel` | 취소<br>Cancel | 계획 중지<br>Stop planning |
| `rc3_video_none` | 아직 영상 계획이 없습니다<br>No video plans yet | 아직 영상 계획이 없습니다. 비용 한도를 정하고 ‘영상 계획 만들기’를 누르세요.<br>No video plan yet. Set a cost limit and press Plan the video. |
| `rc3_video_cap_label` | 비용 상한(USD)<br>Cost cap (USD) | 비용 한도(USD)<br>Cost limit (USD) |
| `rc3_video_cap` | 상한<br>Cap | 한도<br>Limit |
| `rc3_video_cap_required` | 비용 상한을 0보다 크게 입력하세요<br>Enter a cost cap above 0 | 비용 한도를 0보다 크게 입력하세요<br>Enter a cost limit above 0 |
| `rc3_video_call` | 06 영상 요청<br>06 Video request | 영상 계획 작성<br>Video plan writing |
| `rc3_video_checks` | 계획 검사 오류<br>Plan check errors | 고쳐야 할 계획 문제<br>Plan problems to fix |
| `rc3_video_checks_clean` | 계획 검사를 통과했습니다<br>The plan passed its checks | 계획에 문제 없음<br>No problems in the plan |
| `rc3_video_issues` | 영상 요청 이슈<br>Video request issues | 영상 계획 메모<br>Notes on the video plan |
| `rc3_video_status_ready` | 준비됨<br>Ready | 준비 완료<br>Ready |
| `rc3_video_status_running` | 실행 중<br>Running | 계획 세우는 중<br>Planning |
| `rc3_video_status_blocked` | 차단됨<br>Blocked | 확인 필요<br>Needs a look |
| `rc3_video_status_review` | 검토 필요<br>Needs review | 검토 필요<br>Needs your review |
| `rc3_video_generate` | 클립 생성<br>Generate clips | 클립 만들기<br>Make the clips |
| `rc3_video_generating` | 생성 중…<br>Generating… | 만드는 중…<br>Making… |
| `rc3_video_generate_one` | 생성<br>Generate | 이 클립 만들기<br>Make this clip |
| `rc3_video_regenerate` | 다시 생성<br>Regenerate | 다시 만들기<br>Make again |
| `rc3_video_clip_generating` | 생성 중<br>Generating | 영상 만드는 중<br>Rendering |
| `rc3_video_clip_submitting` | 제출 중<br>Submitting | 보내는 중<br>Sending |
| `rc3_video_clip_queued` | 대기 중<br>Queued | 차례 기다리는 중<br>Waiting |
| `rc3_video_clip_queued_for_provider` | 영상 생성 순서 대기 중 (다른 작업이 먼저 진행 중)<br>Waiting for a render slot (other renders are ahead) | 차례를 기다리는 중 (다른 영상을 먼저 만드는 중)<br>Waiting in line (other videos are being made first) |
| `rc3_video_clip_stale` | 오래된 클립: 프레임이나 스토리보드가 바뀌었습니다<br>Stale clip: the frame or storyboard changed | 오래된 클립: 장면이나 스토리보드가 바뀌었습니다<br>Out of date: the frame or storyboard changed |
| `rc3_video_plan_stale` | 스토리보드가 바뀐 오래된 계획<br>Stale plan: the storyboard changed | 오래된 계획: 스토리보드가 바뀌었습니다<br>Out of date: the storyboard changed |
| `rc3_video_prompt_label` | 영상 프롬프트<br>Video prompt | 영상 지시문<br>Video instructions |
| `rc3_video_prompt_edit` | 프롬프트 수정<br>Edit prompt | 지시문 수정<br>Edit instructions |
| `rc3_video_prompt_none` | 아직 영상 프롬프트가 없습니다.<br>No video prompt yet. | 아직 영상 지시문이 없습니다.<br>No video instructions yet. |
| `rc3_video_prompt_older` | 이전 프롬프트로 만든 클립입니다. 다시 만들어 주세요.<br>Made from an older prompt. Redo it. | 이전 지시문으로 만든 클립입니다. 다시 만들어 주세요.<br>Made from older instructions. Make it again. |
| `rc3_video_prompt_intro` | 샷마다 영상 프롬프트를 고칠 수 있습니다. 고친 샷의 기존 클립은 낡은 것으로 표시되며 다시 만들어야 합니다. 클립을 만드는 중에는 고칠 수 없습니다.<br>Fix a shot's video prompt. A shot's existing clip is marked stale and must be redone. Prompts cannot be edited while a clip is being made. | 샷마다 영상 지시문을 고칠 수 있습니다. 고친 샷의 클립은 오래된 것으로 표시되며 다시 만들어야 합니다. 클립을 만드는 중에는 고칠 수 없습니다.<br>You can fix each shot's video instructions. That shot's clip is then marked out of date and must be made again. Instructions cannot be edited while a clip is being made. |
| `rc3_video_prompt_reset_all` | 전체 프롬프트 되돌리기<br>Reset all prompts | 지시문 수정 전체 되돌리기<br>Undo all instruction edits |
| `rc3_video_prompt_reset_all_confirm` | 모든 프롬프트 수정을 버리고 모델이 만든 프롬프트로 되돌릴까요?<br>Discard every prompt edit and go back to the prompts the model made? | 모든 지시문 수정을 버리고 AI가 만든 지시문으로 되돌릴까요?<br>Discard every instruction edit and go back to what the AI wrote? |
| `rc3_video_prompt_reset_shot` | 이 프롬프트 되돌리기<br>Reset this prompt | 이 지시문 되돌리기<br>Undo edits to these instructions |
| `rc3_video_prompt_conflict` | 다른 곳에서 프롬프트가 바뀌었습니다. 최신 내용을 확인한 뒤 다시 수정하세요.<br>The prompts changed elsewhere. Check the latest version and edit again. | 다른 곳에서 지시문이 바뀌었습니다. 최신 내용을 확인한 뒤 다시 고치세요.<br>The instructions changed elsewhere. Check the latest version and edit again. |
| `rc3_video_prompt_sent_with` | 전송된 프롬프트<br>Sent with | 실제로 보낸 지시문<br>What was actually sent |
| `rc3_video_binding_title` | Seedance로 보낸 텍스트<br>Sent to Seedance | 영상 AI에 보낸 글<br>Text sent to the video AI |
| `rc3_video_submit_open` | Seedance 요청<br>Seedance request | 영상 AI 요청 보기<br>Video AI request |
| `rc3_video_refs` | 참조 시트<br>Reference sheets | 참고한 설정화<br>Design sheets referenced |
| `rc3_video_no_sheet` | 시트 없음: {id}<br>No sheet: {id} | 설정화 없음: {id}<br>No sheet: {id} |
| `rc3_video_binding_unnamed` | 이름 없는 시트<br>Unnamed sheet | 이름 없는 설정화<br>Unnamed sheet |
| `rc3_video_sheets_not_sent` | 첫 프레임 모드에서는 시트를 보내지 않습니다. 인물 모습은 프레임에서 가져옵니다.<br>Not sent in first-frame mode: the characters' look comes from the frame. | 장면에서 시작하는 클립에는 설정화를 보내지 않습니다. 인물 모습은 장면에서 가져옵니다.<br>Not sent when the clip starts from the frame: the characters' look comes from the frame. |
| `rc3_video_frame` | 첫 프레임<br>First frame | 첫 장면<br>Opening frame |
| `rc3_video_last_frame` | 마지막 프레임<br>Last frame | 마지막 장면<br>Last frame |
| `rc3_video_first_frame_bound` | 첫 프레임으로 고정<br>bound as the first frame | 이 장면에서 시작<br>starts from this frame |
| `rc3_video_chained_from` | {shot}의 마지막 프레임에서 이어짐<br>continues from the last frame of {shot} | {shot}의 마지막 장면에서 이어짐<br>continues from the last frame of {shot} |
| `rc3_video_beats` | 비트<br>Beats | 이 샷의 대사·지문<br>Lines in this shot |
| `rc3_video_timing` | 타이밍: {source}<br>Timing: {source} | 입모양 타이밍: {source}<br>Lip-sync timing: {source} |
| `rc3_video_draw_use` | 이 클립 사용<br>Use this draw | 이 버전 사용<br>Use this version |
| `rc3_video_draw_current` | 현재 클립<br>Current draw | 현재 버전<br>Current version |
| `rc3_video_draw_used` | 최종 컷에 사용됨<br>Used in final cut | 최종 편집에 사용됨<br>Used in the final cut |
| `rc3_video_history` | 이전 클립 {n}개<br>{n} earlier clips | 이전 버전 {n}개<br>{n} earlier versions |
| `rc3_video_audio_blocked_hint` | 음성 제공자가 준비되지 않아 아무것도 렌더링하거나 청구하지 않았습니다. 키를 고친 뒤 다시 생성하거나, 음성 없는 초안으로 생성하세요.<br>The voice provider is not ready, so nothing was rendered or charged. Fix the key and generate again, or generate a silent draft. | 음성 서비스가 준비되지 않아 아무것도 만들거나 청구하지 않았습니다. 키를 고친 뒤 다시 만들거나, 음성 없는 초안으로 만드세요.<br>The voice service is not ready, so nothing was made or charged. Fix the key and make the clips again, or make a silent draft. |
| `rc3_video_generate_silent_draft` | 음성 없는 초안으로 생성<br>Generate a silent draft | 음성 없는 초안 만들기<br>Make a silent draft |
| `rc3_video_redo_suggested` | 계획 점검이 이 클립에서 실패해 연속 생성이 멈췄습니다. 수정: {fix}. 이 샷을 다시 만든 뒤 생성을 이어가세요.<br>The plan check failed on this clip, so the chain stopped here. Fix: {fix}. Redo this shot, then Generate to go on. | 점검에서 이 클립이 통과하지 못해 이어서 만들기가 멈췄습니다. 수정: {fix}. 이 샷을 다시 만든 뒤 ‘클립 만들기’로 이어가세요.<br>This clip failed its check, so making the clips stopped here. Fix: {fix}. Make this shot again, then press Make the clips to go on. |
| `rc3_video_waived` | 면제됨<br>Waived | 이번엔 건너뜀<br>Skipped this time |
| `rc3_step_approve_storyboard_first` | 먼저 스토리보드의 모든 프레임을 승인하세요.<br>Approve every storyboard frame first. | 먼저 스토리보드의 모든 장면을 승인해 주세요.<br>Approve every storyboard frame first. |
| `rc3_step_approve_script_first` | 먼저 대본을 승인하세요.<br>Approve a script first. | 먼저 대본을 승인해 주세요.<br>Approve a script first. |
| `rc3_video_state_done` | —<br>— | 완성<br>Done |
| `rc3_video_state_review` | —<br>— | 확인 필요<br>Needs a check |
| `rc3_video_state_failed` | —<br>— | 실패<br>Failed |
| `rc3_video_state_busy` | —<br>— | 만드는 중<br>Making |
| `rc3_video_state_waiting` | —<br>— | 대기 중<br>Waiting |
| `rc3_video_count_total` | —<br>— | 클립 {n}개<br>{n} clips |
| `rc3_video_count_done` | —<br>— | 완성 {n}<br>{n} done |
| `rc3_video_count_review` | —<br>— | 확인 필요 {n}<br>{n} to check |
| `rc3_video_count_failed` | —<br>— | 실패 {n}<br>{n} failed |
| `rc3_video_count_busy` | —<br>— | 만드는 중 {n}<br>{n} in progress |

## Final cut workspace

| Key | Before (KO / EN) | After (KO / EN) |
|---|---|---|
| `rc3_cut_step_title` | 최종 컷<br>Final cut | 최종 편집<br>Final cut |
| `rc3_cut_export` | 최종 컷 내보내기<br>Export final cut | 완성본 내보내기<br>Export the episode |
| `rc3_cut_latest` | 최신 컷<br>Latest cut | 최신 버전<br>Latest export |
| `rc3_cut_earlier` | 이전 컷 ({n})<br>Earlier cuts ({n}) | 이전 버전 ({n})<br>Earlier exports ({n}) |
| `rc3_cut_done_toast` | 최종 컷이 준비되었습니다.<br>Your final cut is ready. | 완성본이 준비되었습니다.<br>Your finished episode is ready. |
| `rc3_cut_download_not_final` | 다운로드 (최종 아님)<br>Download (not final) | 내려받기 (완성본 아님)<br>Download (not final) |
| `rc3_cut_blocked_toast` | 내보내기 검사에서 막혀 최종 영상으로 설정하지 않았습니다<br>The export check blocked this cut; it was not set as the final video | 내보내기 점검에서 막혀 완성본으로 정하지 않았습니다<br>The export check stopped this one; it was not set as the final video |
| `rc3_cut_verdict_pass` | 내보내기 검사 통과: 최종 영상<br>Export check passed: final video | 내보내기 점검 통과: 완성본<br>Export check passed: final video |
| `rc3_cut_verdict_blocked` | 내보내기 검사에서 막힘: 최종 영상 아님<br>Export check blocked: not the final video | 내보내기 점검에서 막힘: 완성본 아님<br>Stopped by the export check: not the final video |
| `rc3_cut_verdict_draft` | 음성 없는 초안: 최종 영상이 될 수 없음<br>Silent draft: cannot be the final video | 음성 없는 초안: 완성본이 될 수 없음<br>Silent draft: cannot be the final video |
| `rc3_cut_verdict_accepted` | PD가 수락함: 최종 영상<br>Accepted by the PD: final video | PD가 완성본으로 받아들임<br>Accepted by the PD as the final video |
| `rc3_cut_accept` | 최종 영상으로 수락<br>Accept as the final video | 완성본으로 받아들이기<br>Accept as the final video |
| `rc3_cut_accept_reason_placeholder` | 최종 영상으로 수락하는 이유 (10자 이상)<br>Why this cut is accepted as the final video (10+ characters) | 완성본으로 받아들이는 이유 (10자 이상)<br>Why this export is accepted as the final video (10+ characters) |
| `rc3_cut_verdict_state_unavailable` | 장면 상태를 읽지 못함: 최종 영상 아님<br>Scene state unavailable: not the final video | 장면 상태를 읽지 못함: 완성본 아님<br>Scene details unavailable: not the final video |
| `rc3_cut_verdict_state_unavailable_why` | 검증된 장면 상태를 읽지 못해 사운드를 믹스하지 않았습니다<br>The verified scene state could not be read, so the sound was not mixed | 확인된 장면 상태를 읽지 못해 소리를 섞지 않았습니다<br>The checked scene details could not be read, so the sound was not mixed |
| `rc3_cut_state_unavailable_toast` | 장면 상태를 읽지 못해 이 컷을 최종 영상으로 설정하지 않았습니다<br>The scene state could not be read; this cut was not set as the final video | 장면 상태를 읽지 못해 이 영상을 완성본으로 정하지 않았습니다<br>The scene details could not be read; this export was not set as the final video |
| `rc3_cut_sound_mixed` | 배경음 {beds}개 · 음악 {music}개 · 효과음 {foley}개 믹스됨<br>Sound: {beds} ambience beds, {music} music cues, {foley} Foley cues mixed | 배경음 {beds}개 · 음악 {music}개 · 효과음 {foley}개 믹스됨<br>Sound mixed: {beds} ambience, {music} music, {foley} effects |
| `rc3_cut_sound_unmixed` | 배경음 없이 출력됨: {error}<br>Shipped without the sound bed: {error} | 배경음 없이 내보냄: {error}<br>Exported without background sound: {error} |
| `rc3_cut_vocal` | 목소리 효과 {cues}개 중 {laid}개를 넣음<br>Vocal layer: {laid} of {cues} laid | 목소리 효과 {cues}개 중 {laid}개를 넣음<br>Voice effects: {laid} of {cues} added |
| `rc3_cut_vocal_failed` | 목소리 효과를 넣지 못함: {error}<br>Vocal layer not mixed: {error} | 목소리 효과를 넣지 못함: {error}<br>Voice effects not added: {error} |
| `rc3_cut_note_older_draw` | 샷 {n}: 이전 클립을 사용합니다.<br>Shot {n}: using an earlier draw. | 샷 {n}: 이전 버전 클립을 씁니다.<br>Shot {n}: using an earlier version. |
| `rc3_cut_note_stale` | 샷 {n}: 프레임이나 프롬프트가 클립보다 새롭습니다.<br>Shot {n}: the frame or prompt is newer than the clip. | 샷 {n}: 장면이나 지시문이 클립보다 새롭습니다.<br>Shot {n}: the frame or instructions are newer than the clip. |
| `rc3_cut_no_ready_clips` | 사용할 수 있는 클립이 아직 없습니다. 영상 단계에서 클립을 먼저 만들어 주세요.<br>No clip is ready yet. Make clips in the video step first. | 아직 쓸 수 있는 클립이 없습니다. ‘영상’ 단계에서 클립을 먼저 만들어 주세요.<br>No clip is ready yet. Make the clips in the Video step first. |
| `rc3_cut_captions_note` | 자막은 대사만 넣습니다.<br>Captions show dialogue only. | 자막에는 대사만 들어갑니다.<br>Captions show dialogue only. |
| `rc3_step_make_video_first` | 먼저 영상 단계에서 영상 계획을 만들어 주세요.<br>Make a video plan in the video step first. | 먼저 ‘영상’ 단계에서 영상 계획을 만들어 주세요.<br>Make a video plan in the Video step first. |
| `rc3_ledger_title` | 지속되는 사실 (제안)<br>Lasting facts (proposed) | 다음 회차로 이어질 사실 (제안)<br>Facts that carry over (proposed) |
| `rc3_ledger_note` | 이 화의 스테이징에서 코드가 제안한 사실입니다. 승인한 것만 다음 화로 넘어갑니다.<br>Proposed by code from this episode's staging. Only approved facts reach the next episode. | 이 회차의 배치에서 찾은 사실입니다. 승인한 것만 다음 회차로 넘어갑니다.<br>Found in this episode's blocking. Only approved facts carry over to the next episode. |
| `rc3_ledger_add_hint` | 원문 문단 ID를 적으면 원문 근거로, 비우면 PD가 정한 사실로 기록됩니다.<br>With source paragraph ids it is recorded as sourced; without, as the PD's own fact. | 원작 문단 번호를 적으면 원작 근거로, 비우면 PD가 정한 사실로 기록됩니다.<br>With source paragraph numbers it is recorded as coming from the story; without, as your own fact. |
| `rc3_ledger_entity_id` | 대상 ID<br>Entity ID | 대상 (ID)<br>Who or what (ID) |
| `rc3_ledger_scope_arc` | 아크<br>arc | 이야기 구간<br>story arc |
| `rc3_ledger_sources` | 원문 문단 ID (쉼표로)<br>Source paragraph ids (comma) | 원작 문단 번호 (쉼표로 구분)<br>Source paragraph numbers (comma-separated) |
| `rc3_audio_qa_intelligibility` | 문자 오류율 {value}<br>character error rate {value} | 발음 명료도: 오류율 {value}<br>speech clarity: {value} error rate |
| `rc3_cut_exports_title` | —<br>— | 내보낸 영상<br>Exports |
| `rc3_cut_count_clips` | —<br>— | 클립 {n}개<br>{n} clips |
| `rc3_cut_total_length` | —<br>— | 총 {sec}초<br>{sec}s in total |
| `rc3_cut_state_exported` | —<br>— | 완성본 준비됨<br>Final video ready |
| `rc3_cut_state_ready` | —<br>— | 내보낼 준비 완료<br>Ready to export |

## Story setup (stage 1, shared with the classic pipeline)

The upload, the video settings and the split into episodes. Several keys are shared: `upload_type_label` also appears in the upload manager, and `id_converter_title`/`_subtitle` head the quick-start chat box, so the new wording was chosen to fit both. `upload_dropzone_*` and `chars` are shared more widely and were left as they are.

| Key | Before (KO / EN) | After (KO / EN) |
|---|---|---|
| `id_converter_title` | 스토리각색 AI 에이전트<br>Story Adaptation AI Agent | 원작 준비하기<br>Set up your story |
| `id_converter_subtitle` | 원작을 캐릭터 ID가 포함된 영상 클립 단위 스크립트로 각색합니다<br>Adapts the source into clip-sized scripts with character IDs | 원작을 올려 주세요. 등장인물과 장소를 읽고, 영상으로 만들 회차로 나눠 드려요.<br>Bring your original story. We read its characters and places and split it into episodes for video. |
| `upload_type_label` | 업로드 유형<br>Upload Type | 어떤 원작인가요?<br>What are you adding? |
| `upload_type_novel` | 전체 소설<br>Full Novel | 소설 전체<br>A whole novel |
| `upload_type_novel_desc` | 여러 챕터로 분할이 필요한 소설<br>Novel that needs to be split into chapters | 여러 회차로 나눠 드려요<br>We split it into episodes |
| `upload_type_chapter` | 단일 챕터<br>Single Chapter | 챕터 하나<br>One chapter |
| `upload_type_chapter_desc` | 분할 없이 바로 사용할 챕터<br>Chapter ready to use without splitting | 나누지 않고 그대로 써요<br>Used as it is, without splitting |
| `id_converter_dropzone_hint` | .txt (한국어 소설) 또는 .json (저장된 프로젝트)<br>.txt (Korean Novel) or .json (Saved Project) | 한국어 원작 텍스트(.txt) 또는 저장해 둔 프로젝트 파일(.json)<br>Korean story text (.txt) or a saved project file (.json) |
| `id_converter_current_file` | 현재 파일<br>Current | 현재 파일<br>Current file |
| `id_converter_ready` | 스토리 준비 완료 — 다음 단계로 진행하세요<br>Story ready — continue to the next stage | 원작 준비 완료<br>Story ready |
| `id_converter_video_config` | 영상 구성<br>Video Configuration | 영상 설정<br>Video settings |
| `id_converter_target_duration` | 목표 시간<br>Target Duration | 영상 길이<br>Video length |
| `id_converter_episode_count` | 몇 화<br>Episodes | 회차 수<br>Number of episodes |
| `id_converter_custom_instruction` | 맞춤형 지침 (선택 사항)<br>Custom Instruction (optional) | 추가 요청 (선택)<br>Extra requests (optional) |
| `id_converter_video_config_required` | 영상 구성에서 목표 시간·장르·몇 화를 선택해주세요<br>Please select target duration/genre/episode count in Video Configuration | 영상 길이, 장르, 회차 수를 먼저 골라 주세요<br>Choose the video length, genre and number of episodes first |
| `id_converter_video_config_required_short` | 필수 선택 항목입니다<br>Required | 선택 필요<br>Required |
| `id_converter_select_placeholder` | 선택하세요<br>Select | 선택하세요<br>Choose |
| `id_converter_splitting` | 스토리 분할 중...<br>Splitting story... | 회차로 나누는 중...<br>Splitting into episodes... |
| `id_converter_regenerate_split` | 다시 생성<br>Regenerate | 다시 나누기<br>Split again |
| `id_converter_generate_story_adaptation` | 스토리 각색 생성<br>Generate Story Adaptation | 회차 만들기<br>Create episodes |
| `id_converter_split_result` | 스토리 분할 결과<br>Split Results | 원작을 나눈 결과<br>How your story is split |
| `id_converter_status_analyzing` | 등장인물과 배경을 분석하고 있습니다...<br>Analyzing narrative entities... | 원작의 등장인물과 장소를 읽고 있습니다...<br>Reading the characters and places in your story... |
| `id_converter_status_submitting` | 분석 요청 중...<br>Submitting for analysis... | 원작을 보내는 중...<br>Sending your story... |
| `id_converter_invalid_json` | 잘못된 JSON 파일입니다.<br>Invalid JSON file | 프로젝트 파일을 열 수 없습니다.<br>This project file could not be opened |
| `id_converter_save_project` | 프로젝트 JSON 저장<br>Save Project JSON | 프로젝트 파일로 저장<br>Save as a project file |
| `id_converter_reset` | 초기화 / 새 파일<br>Reset / New File | 새 파일로 다시 시작<br>Start over with a new file |
| `id_converter_glossary_dropped_title` | 용어집에서 삭제된 장소<br>Locations dropped from glossary | 용어집에서 빠진 장소<br>Places removed from the story glossary |
| `id_converter_glossary_dropped_body` | 이번 재실행으로 용어집에서 장소가 삭제되었으나, 다음 배경이 해당 장소를 계속 참조하고 있습니다:<br><br>{rooms}<br><br>되돌리면 이전 용어집이 복원됩니다. 변환된 텍스트는 이미 새 용어집 기준으로 생성되었으므로, 되돌린 뒤 변환을 다시 실행해 주세요.<br>This rerun removed location(s) from the glossary that the following background(s) still resolve to:<br><br>{rooms}<br><br>Reverting restores the previous glossary. The converted text was already produced against the new one, so rerun the conversion after reverting. | 다시 실행하면서 용어집에서 일부 장소가 빠졌지만, 아래 배경은 아직 그 장소를 쓰고 있습니다:<br><br>{rooms}<br><br>되돌리면 이전 용어집이 돌아옵니다. 원작 글은 이미 새 용어집으로 준비되었으니, 되돌린 뒤 원작 준비를 다시 실행해 주세요.<br>Running this again removed some places from the story glossary, but these backgrounds still use them:<br><br>{rooms}<br><br>Undoing brings back the previous glossary. The story text was already prepared with the new one, so run the story setup again after undoing. |
| `id_converter_glossary_revert_confirm` | 용어집 되돌리기<br>Revert Glossary | 이전 용어집으로 되돌리기<br>Bring back the previous glossary |
| `id_converter_source_title` | —<br>— | 원작<br>Your original story |
| `id_converter_parts_one` | —<br>— | 1개 파트<br>1 part |

## Forms pass (edit forms, identity, art style, sheets)

Readable labels for the reworked forms. Raw ids in the shot editor (actor refs, sheet ids, kinds) now show readable names; the raw values stay in aria-labels and tooltips that tests pin.

| Key | Before (KO / EN) | After (KO / EN) |
|---|---|---|
| `rc3_identity_title` | 아이덴티티 자산 (키프레임과 클립에는 시트 대신 잘라낸 이미지가 갑니다)<br>Identity assets (keyframes and clips get these crops, not the whole sheet) | 얼굴·몸 이미지<br>Face and body crops |
| `rc3_identity_cut` | 지금 자르기 (유료, 소액)<br>Cut now (paid, small) | 지금 자르기 · 소액 유료<br>Cut now · small cost |
| `rc3_identity_recut` | 다시 자르기 (유료, 소액)<br>Cut again (paid, small) | 다시 자르기 · 소액 유료<br>Cut again · small cost |
| `rc3_identity_variant_of` | 같은 인물의 다른 나이:<br>Same person as: | 같은 인물의 다른 나이<br>Same person at another age |
| `rc3_identity_face_hidden` | 원작에서 얼굴이 나오지 않음 (얼굴을 그리지 않습니다)<br>The source never shows this face (it is not drawn) | 원작에서 얼굴이 나오지 않음<br>The story never shows this face |
| `rc3_sheets_references_add` | 이미지 올리기<br>Upload images | 이미지 올리기<br>Add images |
| `rc3_identity_hint` | —<br>— | 키프레임과 클립에는 설정화 전체 대신 이 잘라낸 이미지가 들어갑니다.<br>Keyframes and clips get these crops instead of the whole sheet. |
| `rc3_identity_face_hidden_hint` | —<br>— | 얼굴을 그리지 않고 목 아래만 씁니다.<br>The face is never drawn; only the neck-down crop is used. |
| `rc3_identity_settings` | —<br>— | 그리는 방식<br>How this character is drawn |
| `rc3_sheets_autosave` | —<br>— | 칸을 벗어나면 자동으로 저장돼요.<br>Each box saves when you click outside it. |
| `rc3_direction_group_moment` | —<br>— | 장면 흐름<br>What happens |
| `rc3_direction_group_camera` | —<br>— | 촬영 방식<br>How it is filmed |
| `studio_form_unsaved` | —<br>— | 저장하지 않은 변경 사항<br>Unsaved changes |
| `propdesigner_style_autosave` | —<br>— | 바꾸면 자동으로 저장돼요.<br>Changes save automatically. |
| `rc3_identity_age_label` | —<br>— | 나이 메모<br>Age note |
| `rc3_kind_character` | —<br>— | 캐릭터<br>Character |
| `rc3_kind_background` | —<br>— | 배경<br>Place |
| `rc3_kind_prop` | —<br>— | 소품<br>Prop |
