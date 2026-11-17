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
| `rc3_series_join` | 이 화의 ID {ids}개 중 {recurring}개가 시리즈의 다른 화에도 나오고, 그중 {withSheet}개는 그곳에 시트가 있습니다. 다시 그리지 않고 쓸 수 있는 시트: {offers}개<br>{recurring} of this episode's {ids} IDs also appear in other episodes of the series, and {withSheet} of them have a sheet there. Sheets you can use without a redraw: {offers} | 이 회차의 이름 {ids}개 중 {recurring}개가 시리즈의 다른 회차에도 나오고, 그중 {withSheet}개는 이미 설정화가 있습니다. 다시 그리지 않고 쓸 수 있는 설정화: {offers}개<br>{recurring} of the {ids} names in this episode also appear in other episodes, and {withSheet} of them already have a sheet. Sheets you can reuse without drawing again: {offers} |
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

