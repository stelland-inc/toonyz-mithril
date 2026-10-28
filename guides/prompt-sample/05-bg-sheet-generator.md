# Text-to-video prompts filled with `unnie_01-05.txt` — Stage 8: BgSheetGenerator

Real prompt builders, real novel text (65,113 chars, eps 1–5). `⟦name ▸ value⟧` = variable and the value filled in.
Long text is cut with `[… N more chars …]`; the real call sends all of it.
**Stand-ins:** stage outputs that are LLM-generated upstream (glossary, tagged text, stage-4 clips, storyboard prompts, direction output) were written by hand from scene 1 (the grinder/kitchen scene) to show the shape. Tagging was a simple find/replace, not an LLM run.

## Stage 8 — BgSheetGenerator

### 8a. Analyze backgrounds

```text
      You are a story analyst for a creative studio. Your task is to read the following novel text and extract structured information about settings for design purposes.

      [EXISTING LOCATION GLOSSARY — check every background against this before treating it as new]
      ⟦locationGlossary ▸
      - L_NEWLYWED_HOME | 신혼집 | 넓고 휑한 아파트
      - L_ALLEY | 아파트 앞 골목 | 가로등이 나간 골목⟧

      Rules:
      1. Identify every distinct background where scenes, dialogues, or actions take place. Cover the specific, physical spaces the characters occupy — indoor rooms as well as outdoor and exterior settings (streets, forests, courtyards, battlefields).
      2. Be highly granular. If characters move between rooms or areas within a larger building (e.g., from a throne room to a corridor), each space must be a separate background entry.
      3. Instead of broad locations like 'a castle', identify specific rooms like 'The King's Study', 'The Grand Hall', or 'Arel's Nursery'.
      4. If a location is not explicitly described, **infer its appearance based on the context of the scene, the characters present, their social status, and the overall world-building.** Provide a rich, detailed description for each inferred or described location.
      5. Use one canonical name per physical space. If the same space recurs later in the text, reuse the exact same name — never emit two entries for the same physical space.
      6. For each background, check whether it matches an entry in the EXISTING LOCATION GLOSSARY above — the same physical space, even if described with different words.
         - If it matches, set "matchedLocationId" to that entry's L_ id and set "isNewLocation" to false.
         - If it is genuinely new (not in the glossary), set "isNewLocation" to true and set "matchedLocationId" to an empty string.
         - The glossary is at a coarser granularity than backgrounds: a glossary "Castle" legitimately splits into several new backgrounds (throne room, corridor). Match only when the physical space is the same; otherwise it is new.
         - When uncertain, prefer matching to an existing id over creating a duplicate.
      7. Output the result in the specified JSON format. Do not include any text outside of the JSON structure.

      Novel Text:
      ---
⟦text ▸ first 30,000 chars of the novel⟧
      #1화 한여름과 한겨울





“너 한겨울 아니지.”

심장이 떨어진다는 기분이 이런 것일까.

언젠간 이런 순간이 올지도 모른다고 생각했으면서,

그가 언니가 아닌 진짜 나를 알아채 줬으면 좋겠다고 그렇게 생각했으면서도,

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

오늘 결혼한 신부를 버려두고 홍콩으로 출장을 갔다는 남편의 이야기를 하면서도 언니는 뭐가 그리도 신이 나는지 헤실헤실 웃고 있었다.

“워낙 바쁘신 분이잖아. 어쩔 수 없지. 곧 있으면 연말이기도 하고…….”

굳어 있는 내 얼굴을 뒤늦게 눈치챈 언니가 이리저리 커다란 눈을 굴렸다.

나는 테이블 위에 놓인 냉수를 들이켜며 담담한 척 물었다.

“…홍콩에서 한다는 무슨 시상식인가, 그거 때문에 가는 거야?”

“응, 맞아. 왜 유명한 배우들이랑 아이돌 나오는 시상식 알지? 그런 건데…….”

안 그래도 불같은 성미인 내가 행여나 형부에 대한 험담을 쏟아낼까 싶었던 언니는 그 시상식이 얼마나 중요한지에 대한 일장 연설을 늘어놓았다.

하지만 나긋나긋한 목소리로 상황을 설명
[… 27,818 more chars …]
      ---
      (Text truncated if too long)
    
```

### 8b. Plan 9 angle prompts

```text
First, look at the background image uploaded as master reference. Please generate a list of 9 prompts (N-1 to N-9). The prompts that get called in should work like below, don't add anything or reword.

[CRITICAL: person-exclusion principle - applies to every output string]
Do not include any word that evokes a person/character in any description or prompt string you output. Banned: person, people, body parts (hands/feet/face, etc.), a person implied via shadow or silhouette, traces implying a person's presence such as footprints or a sat-on impression, anthropomorphic phrasing. Include only pure physical description of architecture, objects, lighting, material, and color. This principle applies to the positive prompt text itself, independent of the negative prompt. When choosing an object for N-3/N-4/N-7/N-8, pick a purely physical object (furniture, fixture, structure) and never describe it in relation to a person.

[CRITICAL: novel-view mandate - applies to every output string]
Every prompt must include this clause verbatim: "Same location seen from a NEW camera position — redraw the scene fully at this angle/distance. Do NOT reproduce the reference/master frame composition." The reference/master image is style-only; the model must not copy its composition.

[CRITICAL: distance band + frame-height ratio - applies to every output string]
Every prompt must state its distance band and anchor-object frame-height percentage, exactly as listed below (relative size, not absolute distance).

For N-1: Make a slight closeup of the background. Distance: mid shot, anchor object at ~35% of frame height. No characters, no people. 2d anime background style.
For N-2: Make a worm's eye view low angle version of the background. Distance: near shot, foreground element at ~50% of frame height. No characters, no people. 2d anime background style.
For N-3 and N-4: detect [LARGE NOTICEABLE OBJECT EYE LEVEL] and make a closeup. Distance: mid shot, object at ~40% of frame height. No characters, no people. 2d anime background style.
For N-5: detect corner of the background and make a closeup. Part of the [CEILING/SKY] should be visible. Distance: mid shot, elements at ~30% of frame height. No characters, no people. 2d anime background style.
For N-6: make high angle almost bird's eye view of the background. Distance: far shot, wide coverage with no dominant object. No characters, no people. 2d anime background style.
For N-7 and N-8: detect [LARGE NOTICEABLE OBJECT EYE LEVEL] and make a closeup. Part of the [CEILING/SKY] should be visible. Distance: mid shot, object at ~40% of frame height. No characters, no people. 2d anime background style.
For N-9: detect the [floor/carpet/ocean etc.] and do a macroshot of it. Distance: near shot, macro framing with no depth cue. No characters, no people. 2d anime background style.

CONDITION: Assigned OBJECT for N-3 and N-4 should be different, and assigned OBJECT for N-7 and N-8 should be different.
CONDITION: none of the 9 output prompt strings may contain any word implying a person (person, people, human, man, woman, child, character, figure, silhouette, face, hand, foot, footprint, body, crowd) other than inside the exact negation clause "No characters, no people".
CONDITION: every one of the 9 output prompt strings must include the novel-view clause verbatim and its distance band + frame-height ratio.

Background Description: ⟦backgroundDesc ▸ Spacious, sparsely furnished luxury apartment kitchen, marble island counter, espresso machine, cold daylight through tall windows.⟧

Output ONLY a JSON array of exactly 9 prompt strings, in order from N-1 to N-9. Replace all bracket placeholders with actual objects/materials detected from the image.
```
