"""#1147 R2, R3: the must-have rule is added to 02 once, after the canon rule, and the other templates do not change."""

from app.core.rc3_canon import CANON_RULE
from app.prompts.rc3_must_have import MUST_HAVE_RULE
from app.prompts.rc3_templates import (
    ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_MUST_HAVE_PROMPT as CANON_MH,
)
from app.prompts.rc3_templates import ACTIVE_RC3_ADAPTATION_SCRIPT_CANON_PROMPT as CANON
from app.prompts.rc3_templates import ACTIVE_RC3_ADAPTATION_SCRIPT_MUST_HAVE_PROMPT as MH
from app.prompts.rc3_templates import ACTIVE_RC3_ADAPTATION_SCRIPT_PROMPT as BASE
from app.prompts.rc3_templates import (
    ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT,
    adaptation_script_template,
)
from app.prompts.registry import ALL_PROMPT_TEMPLATES, ENGLISH_TEMPLATES


def test_the_rule_comes_once_after_the_base_text_and_after_the_canon_rule():
    assert MH.render() == BASE.render() + "\n\n" + MUST_HAVE_RULE
    assert CANON_MH.render() == CANON.render() + "\n\n" + MUST_HAVE_RULE
    assert CANON_MH.render().index(CANON_RULE) < CANON_MH.render().index(MUST_HAVE_RULE)
    assert MH.render().count(MUST_HAVE_RULE) == CANON_MH.render().count(MUST_HAVE_RULE) == 1


def test_the_rule_does_not_allow_new_dialogue_from_narration():
    assert "새로 만들지 않는다" in MUST_HAVE_RULE and "status=review" in MUST_HAVE_RULE


def test_the_picker_chooses_by_canon_and_points():
    assert adaptation_script_template(False, False) is BASE
    assert adaptation_script_template(True, False) is CANON
    assert adaptation_script_template(False, True) is MH
    assert adaptation_script_template(True, True) is CANON_MH


def test_existing_templates_are_unchanged():
    assert MUST_HAVE_RULE not in BASE.render() and MUST_HAVE_RULE not in CANON.render()
    assert MUST_HAVE_RULE not in ACTIVE_RC3_STORY_UNDERSTANDING_PROMPT.render()
    assert (BASE.version, CANON.version) == ("v11", "v7")


def test_the_variants_are_registered_with_english_siblings():
    ids = {t.id for t in ALL_PROMPT_TEMPLATES}
    assert {"rc3_adaptation_script_must_have", "rc3_adaptation_script_canon_must_have"} <= ids
    assert {"rc3_adaptation_script_must_have_en", "rc3_adaptation_script_canon_must_have_en"} <= ids
    assert MUST_HAVE_RULE in ENGLISH_TEMPLATES["rc3_adaptation_script_must_have"].render()
