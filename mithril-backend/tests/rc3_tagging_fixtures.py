"""Audit RC3-01 fixtures: real lines from the sandbox test story "사방신의 수호자 1화" (project itLepdDGJt8o4coUQM7y,
batch 00e69008), as uploaded and as the legacy A2 tag-only pass returned them, plus that project's real glossary.

Short excerpts only (owner decision D8). The full 288-chunk regression set stays outside the repo.
"""

GLOSSARY = [
    {"name": "나린", "type": "CHARACTER", "role": "main", "variants": [
        {"id": "C_NARIN_PRESENT", "gender": "female", "genderEvidence": "그녀는", "ageCategory": "young_adult",
         "description": "20대 초반, 검은 머리, 무사안일주의 성격의 여대생"},
        {"id": "C_NARIN_CHILD", "gender": "unknown", "genderEvidence": "", "ageCategory": "pre_teen",
         "description": "8세, 검은 머리, 볼우물이 깊게 패인 귀여운 여자아이, 원피스가 엉망진창"},
    ]},
    {"name": "백은호", "type": "CHARACTER", "role": "main", "variants": [
        {"id": "C_EUNHO_PRESENT", "gender": "unknown", "genderEvidence": "", "ageCategory": "young_adult",
         "description": "20대 초반 추정, 은발에 가까운 회색 머리, 흑주 같은 새까만 눈동자, 큰 키와 넓은 어깨의 미남"},
        {"id": "C_EUNHO_CHILD", "gender": "unknown", "genderEvidence": "", "ageCategory": "pre_teen",
         "description": "8세 추정, 얼굴이 보이지 않는 남자아이, 순수한 애정을 지님"},
    ]},
    {"name": "남자아이의 형", "type": "CHARACTER", "role": "extra", "variants": [
        {"id": "C_BOYS_BROTHER_CHILD", "gender": "unknown", "genderEvidence": "", "ageCategory": "pre_teen",
         "description": "남자아이의 형, 꿈속에서 언급됨"},
    ]},
    {"name": "나린의 핸드폰", "type": "ITEM", "variants": [
        {"id": "I_NARIN_CELLPHONE", "description": "알람이 맹렬하게 울리는 나린의 핸드폰"},
    ]},
    {"name": "나린의 자취방", "type": "LOCATION", "variants": [
        {"id": "L_NARIN_STUDIO_APARTMENT", "description": "좁디좁은 5평짜리 나린의 자취방, 익숙한 천장과 벽지 무늬"},
    ]},
    {"name": "꿈속의 야외", "type": "LOCATION", "variants": [
        {"id": "L_DREAM_OUTDOORS", "description": "싱그러운 5월의 푸르른 하늘 아래, 햇살이 쏟아지는 야외"},
    ]},
]

# Text before the excerpts below, so "나린" has been named (it is, many times, in the real chunk).
NAMED = "라는 생각을 하자마자 나린은 곧 깨달았다.\n"

# (original line, the legacy tagger's line) — real pairs.
PURE_SWAP = (
    "사실 나린은 이런 꿈을 자주 꾸었다. 지금처럼, 마치 제3자나 관객이 된 것 같은 시선이었다. "
    "그 시선으로, 꿈속의 아이들 모습을 지켜보곤 했던 것이다.",
    "사실 C_NARIN_PRESENT은 이런 꿈을 자주 꾸었다. 지금처럼, 마치 제3자나 관객이 된 것 같은 시선이었다. "
    "그 시선으로, 꿈속의 아이들 모습을 지켜보곤 했던 것이다.",
)
MAY = (
    "싱그러운 5월의 어느 날. 푸르른 하늘에서 쏟아져 내린 햇살이 보석처럼 빛났다.",
    "L_DREAM_OUTDOORS의 어느 날. L_DREAM_OUTDOORS에서 쏟아져 내린 햇살이 보석처럼 빛났다.",
)
FACELESS = (
    "얼굴이 보이지 않는 그 남자아이는 어린 나린을 꼬옥 안고선 이렇게 말했다.",
    "C_EUNHO_CHILD는 C_NARIN_CHILD를 꼬옥 안고선 이렇게 말했다.",
)
ALARM = (
    "나린은, 아스라이 멀어지는 그의 모습에 안타깝게 소리쳤다. 그러나 당연하게도 그를 잡을 순 없었다. "
    "그녀의 손에 잡히는 것은 알람이 맹렬하게 울리고 있는 핸드폰뿐이었다. 그제야 나린의 눈에 익숙한 천장과 "
    "익숙한 벽지 무늬가 들어왔다. 좁디좁은 5평짜리 그녀의 자취방이었다.",
    "C_NARIN_PRESENT은, 아스라이 멀어지는 C_EUNHO_CHILD의 모습에 안타깝게 소리쳤다. 그러나 당연하게도 "
    "C_EUNHO_CHILD를 잡을 순 없었다. C_NARIN_PRESENT의 손에 잡히는 것은 I_NARIN_CELLPHONE뿐이었다. 그제야 "
    "C_NARIN_PRESENT의 눈에 익숙한 천장과 익숙한 벽지 무늬가 들어왔다. 좁디좁은 5평짜리 L_NARIN_STUDIO_APARTMENT이었다.",
)
UNCHANGED = "“어?... 어어?!...”\n그런데 그때 남자아이의 몸이 신기루처럼 점점 사라지기 시작했다. 아리송한 말만 남기고선 말이다."
DIALOGUE = "“위험한 일이 닥치면... 반드시 나를 불러. 내 이름은 은호다, 백은호.”"
