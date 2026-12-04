"""Two runs of Step 1 on QA-S1 episode 1, as their glossaries would come back: written by hand for the A-06 tests, from the
names of ``tests/fixtures/qa_s1/e1.txt`` (QA-S1 is the only authorized test material, P6). No recorded run is used: the
recorded glossaries of M1-4's A1 come from blocked material.

The second run calls the same people by other IDs, as a model does (audit C-02): 하윤 becomes ``C_YUN`` (same name, same
age), 미라 keeps her ID, the necklace is ``I_PENDANT`` (same name), and 태오 appears, named for the first time. So, against
the first run: 하윤 and the necklace are attached, 미라 is held, and 태오 is a question (records of his kind exist, so he
is never simply new).
"""
from __future__ import annotations

import copy

from app.core import rc3_step3_resolver as resolver

RUN_1 = [
    {"name": "하윤", "type": "CHARACTER", "role": "main", "variants": [{"id": "C_HAYUN", "ageCategory": "teenager"}]},
    {"name": "미라", "type": "CHARACTER", "role": "supporting", "variants": [{"id": "C_MIRA", "ageCategory": "middle_aged"}]},
    {"name": "도겸", "type": "CHARACTER", "role": "supporting", "variants": [{"id": "C_DOGYEOM", "ageCategory": "teenager"}]},
    {"name": "목걸이", "type": "ITEM", "variants": [{"id": "I_NECKLACE"}]},
]

RUN_2 = [
    {"name": "하윤", "type": "CHARACTER", "role": "main", "variants": [{"id": "C_YUN", "ageCategory": "teenager"}]},
    {"name": "미라", "type": "CHARACTER", "role": "supporting", "variants": [{"id": "C_MIRA", "ageCategory": "middle_aged"}]},
    {"name": "목걸이", "type": "ITEM", "variants": [{"id": "I_PENDANT"}]},
    {"name": "태오", "type": "CHARACTER", "role": "supporting", "variants": [{"id": "C_TAEO", "ageCategory": "young_adult"}]},
]


def run(glossary):
    """A run's entries, as the server makes them from its glossary."""
    return resolver.entries(copy.deepcopy(glossary))
