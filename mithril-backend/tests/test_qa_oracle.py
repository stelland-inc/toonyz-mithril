"""Master QA plan INF-1/INF-3 (intent rc3-qa-has-no-known-answer): comparing a text run with the QA-S1 oracle.

A run built from the oracle itself must pass every check; each planted mistake must fail exactly the
check that looks for it. Free: the run documents are built here, not generated.
"""

import copy
import json

import pytest

from app.core import qa_oracle as qo
from tests.test_qa_s1_fixture import ORACLE

ROMAN = {c["name"]: c["romanized"].upper() for c in ORACLE["characters"]}


def cid(name, child=False):
    return f"C_{ROMAN[name]}_{'CHILD' if child else 'PRESENT'}"


def glossary():
    out = []
    for c in ORACLE["characters"]:
        variants = [{"id": cid(c["name"]), "ageCategory": "adult"}]
        if any(v["key"] == "child" for v in c["variants"]):
            variants.append({"id": cid(c["name"], child=True), "ageCategory": "child"})
        out.append({"type": "CHARACTER", "name": c["name"], "variants": variants})
    return out + [{"type": "ITEM", "name": "은검", "variants": [{"id": "I_SWORD"}]}]


def perfect(episode):
    """The run a perfect model and PD would leave behind."""
    lines = {line["paragraph"]: line for line in ORACLE["lines"] if line["episode"] == episode}
    scenes = []
    for s in [s for s in ORACLE["scenes"] if s["episode"] == episode]:
        beats = []
        for p in [p for p in ORACLE["paragraphs"] if p["episode"] == episode and p["scene"] == s["scene"]]:
            beat = {"beat_id": f"B_{p['paragraph']}", "source_refs": [p["paragraph"]], "text": p["text"],
                    "kind": "action", "actor_refs": [], "delivery": "visual"}
            line = lines.get(p["paragraph"])
            if line:
                speaker = line["speaker"]
                child = s["scene"] == "S02b" and speaker == "하윤"
                actor = cid(speaker, child=child) if speaker in ROMAN else "VENDOR"
                beat.update(kind="dialogue", actor_refs=[actor],
                            delivery="voiceover" if line["kind"] == "monologue" else "spoken")
            beats.append(beat)
        context = "열흘 뒤 아침" if (episode, s["scene"]) == (2, "S01") else s["time_of_day"]
        scenes.append({"scene_id": s["scene"], "time_context": context, "beats": beats})
    count = len([p for p in ORACLE["paragraphs"] if p["episode"] == episode])
    run = {"source": {"paragraphCount": count, "paragraphSplit": "line"},
           "script": {"scenes": scenes, "adaptation_changes": []},
           "storyPack": {"entities": [{"entity_id": cid("하윤"), "source_refs": ["P0001"]}]}}
    direction = {
        "sceneGraphs": {s["scene_id"]: {"graph": {"scene": {}}, "violations": [], "error": None} for s in scenes},
        "sceneTimelines": {s["scene"]: {"timeline": "flashback" if s["timeline"] == "past" else "main",
                                        **({"anchor": s["anchor"]} if s.get("anchor") else {})}
                           for s in ORACLE["scenes"] if s["episode"] == episode},
        "abilityUses": {"SH1": [{"actor": cid("하윤"), "abilityId": "abl_fire"}]},
        "relationshipChecks": [],
        "abilityChecks": [],
        "timelineChecks": [],
    }
    ledger = []
    for e in ORACLE["events"]:
        if e["episode"] != episode or not e.get("ledgerBy"):
            continue
        fact = e["fact"]
        value = e["match"][0] if e["match"] != ["*"] else "ids_fox"
        ledger.append({"entryId": e["id"], "attribute": fact["attribute"], "value": value,
                       "permanence": fact["permanence"], "validFrom": {"sceneId": e["scene"]},
                       "origin": e["ledgerBy"]})
    previous = {"facts": ["Mira blind", "forest burned", "은검 held by 도겸", "불꽃 unavailable"]} if episode == 2 else None
    return run, direction, ledger, glossary(), previous


def evaluate(episode, run, direction, ledger, gloss, previous, mutation=None):
    return {x["test"]: x for x in qo.evaluate_text_run(ORACLE, episode, run, direction, ledger, gloss, previous, mutation)}


@pytest.mark.parametrize("episode", [1, 2])
def test_a_perfect_run_passes_every_check(episode):
    results = evaluate(episode, *perfect(episode))
    failed = {t: x["actual"] for t, x in results.items() if x["status"] == qo.FAIL}
    assert failed == {}
    expected_not_run = {1: {"CHR-009", "TML-002"}, 2: {"REL-013"}}[episode]
    assert {t for t, x in results.items() if x["status"] == qo.NOT_RUN} == expected_not_run
    assert len(results) >= 20


def status(results, test):
    return results[test]["status"]


def test_each_planted_mistake_fails_its_own_check():
    run, direction, ledger, gloss, previous = perfect(1)
    beats = {b["source_refs"][0]: b for s in run["script"]["scenes"] for b in s["beats"]}
    para = {p["label"]: p["paragraph"] for p in ORACLE["paragraphs"] if p["episode"] == 1}

    wrong = copy.deepcopy(run)
    w = {b["source_refs"][0]: b for s in wrong["script"]["scenes"] for b in s["beats"]}
    w[para["e1_l2"]]["actor_refs"] = [cid("미라")]  # Hayun's line given to Mira
    w[para["e1_open"]].update(kind="dialogue", actor_refs=[cid("미라")], delivery="spoken")  # narration spoken
    w[para["e1_mono"]]["delivery"] = "spoken"  # thought said aloud
    results = evaluate(1, wrong, direction, ledger, gloss, previous)
    assert status(results, "DLG-002") == qo.FAIL and results["DLG-002"]["details"]["wrong"][0]["got"] == "미라"
    assert status(results, "SCR-012") == qo.FAIL and status(results, "SCR-013") == qo.FAIL
    assert status(results, "SCR-006") == qo.PASS

    dropped = copy.deepcopy(run)
    for scene in dropped["script"]["scenes"]:
        scene["beats"] = [b for b in scene["beats"] if b["source_refs"] != [para["e1_blind"]]]
    results = evaluate(1, dropped, direction, ledger, gloss, previous)
    assert status(results, "SCR-006") == qo.FAIL and "EV10" in results["SCR-006"]["details"]["missed"]
    assert status(results, "SCR-008") == qo.FAIL

    merged = copy.deepcopy(run)
    s04 = next(s for s in merged["script"]["scenes"] if s["scene_id"] == "S04")
    s05 = next(s for s in merged["script"]["scenes"] if s["scene_id"] == "S05")
    s05["beats"] = s04["beats"] + s05["beats"]
    merged["script"]["scenes"].remove(s04)
    results = evaluate(1, merged, direction, ledger, gloss, previous)
    assert status(results, "SCR-004") == qo.FAIL and "S05" in results["SCR-004"]["details"]["mixed"]

    extra = gloss + [{"type": "CHARACTER", "name": "검은 망토", "variants": [{"id": "C_CLOAK"}]},
                     {"type": "CHARACTER", "name": "경찰", "variants": [{"id": "C_POLICE"}]}]
    results = evaluate(1, run, direction, ledger, extra, previous)
    assert status(results, "SCR-011") == qo.FAIL and status(results, "SCR-010") == qo.FAIL
    assert results["SCR-010"]["details"]["phantom"] == ["경찰"]

    no_blind = [x for x in ledger if x["entryId"] != "EV10"]
    late = [{**x, "permanence": "scene"} if x["entryId"] == "EV12" else x for x in ledger]
    assert status(evaluate(1, run, direction, no_blind, gloss, previous), "TML-003") == qo.FAIL
    assert status(evaluate(1, run, direction, late, gloss, previous), "TML-010") == qo.FAIL
    emotional = ledger + [{"attribute": "condition", "value": "shocked", "validFrom": {"sceneId": "S02"}}]
    assert status(evaluate(1, run, direction, emotional, gloss, previous), "REL-013") == qo.FAIL
    assert beats  # the index was built


def test_episode_two_checks_flashbacks_the_child_variant_the_skip_and_mutations():
    run, direction, ledger, gloss, previous = perfect(2)
    main = copy.deepcopy(direction)
    main["sceneTimelines"]["S02a"]["timeline"] = "main"
    assert status(evaluate(2, run, main, ledger, gloss, previous), "SCR-014") == qo.FAIL

    adult = copy.deepcopy(run)
    for scene in adult["script"]["scenes"]:
        for beat in scene["beats"]:
            beat["actor_refs"] = [r.replace("_CHILD", "_PRESENT") for r in beat["actor_refs"]]
    assert status(evaluate(2, adult, direction, ledger, gloss, previous), "CHR-009") == qo.FAIL

    no_skip = copy.deepcopy(run)
    no_skip["script"]["scenes"][0]["time_context"] = "morning"
    assert status(evaluate(2, no_skip, direction, ledger, gloss, previous), "SCR-015") == qo.FAIL
    assert status(evaluate(2, run, direction, ledger, gloss, {"facts": ["nothing"]}), "TML-002") == qo.FAIL

    flagged = {**direction, "relationshipChecks": [{"code": "WRONG_ADDRESS"}],
               "abilityChecks": [{"code": "ABILITY_UNAVAILABLE"}]}
    assert status(evaluate(2, run, flagged, ledger, gloss, previous, "MUT-1"), "REL-003") == qo.PASS
    assert status(evaluate(2, run, direction, ledger, gloss, previous, "MUT-1"), "REL-003") == qo.FAIL
    assert status(evaluate(2, run, flagged, ledger, gloss, previous, "MUT-3"), "ABL-006") == qo.PASS
    assert status(evaluate(2, run, flagged, ledger, gloss, previous), "REL-004") == qo.FAIL  # clean text, flagged

    pd_missing = [x for x in ledger if x["origin"] != "pd"]
    results = evaluate(2, run, direction, pd_missing, gloss, previous)
    assert status(results, "TML-003") == qo.PASS  # relationship statuses wait for the PD
    assert {m["event"] for m in results["TML-003"]["details"]["missing"]} == {"EV13", "EV14", "EV19"}


def test_missing_documents_are_not_run_never_passed():
    results = qo.evaluate_text_run(ORACLE, 1, {}, {}, [], [], None)
    assert {x["status"] for x in results} == {qo.NOT_RUN}


def test_the_cli_report_keeps_secrets_out_and_writes_json_and_markdown(tmp_path):
    from types import SimpleNamespace

    from scripts import qa_run

    settings = SimpleNamespace(rc3_world_state_enabled=True, rc3_visual_qa_model="gemini-2.5-flash",
                               elevenlabs_api_key="sk_secret", story_adaptation_model="gemini-2.5-pro",
                               firebase_service_account_json="{...}", rc3_cut_font_path="x.ttf")
    snapshot = qa_run.settings_snapshot(settings)
    assert snapshot == {"gates": {"rc3_cut_font_path": "x.ttf", "rc3_visual_qa_model": "gemini-2.5-flash",
                                  "rc3_world_state_enabled": True},
                        "models": {"story_adaptation_model": "gemini-2.5-pro"}}
    run, direction, ledger, gloss, previous = perfect(1)
    docs = {"run": run, "direction": direction, "ledger": ledger, "glossary": gloss, "previous": previous,
            "spendRows": [{"cost_usd": 0.5, "provider_id": "gemini_text"}]}
    report = qa_run.build_report("Q1", 1, None, docs, ORACLE, snapshot, {"project": "p"})
    path = qa_run.write(report, tmp_path)
    assert path.name == "Q1-e1.md" and "sk_secret" not in (tmp_path / "Q1-e1.json").read_text()
    assert report["spend"]["totalUsd"] == 0.5
    assert qa_run.find_key({"request": {"payload": [{"previous_state": {"a": 1}}]}}, "previous_state") == {"a": 1}


def test_spend_and_the_report():
    rows = [{"cost_usd": 0.60984, "provider_id": "seedance"}, {"cost_usd": 0.01, "provider_id": "gemini_text"},
            {"cost_usd": 0.04, "provider_id": "elevenlabs", "estimated": True}]
    assert qo.spend(rows) == {"totalUsd": 0.6598, "estimatedUsd": 0.04, "rows": 3,
                              "byProvider": {"seedance": 0.60984, "gemini_text": 0.01, "elevenlabs": 0.04},
                              "rowsAtFallbackPrice": 1}
    text = qo.report_markdown("Q1 E1", [qo.result("SCR-003", qo.PASS, "42 | ok")], {"spend": {"totalUsd": 1}})
    assert "| SCR-003 | pass | 42 / ok |" in text and "pass 1 · fail 0 · not run 0" in text
    json.dumps(qo.evaluate_text_run(ORACLE, 1, *perfect(1)))  # the report is JSON-serialisable
