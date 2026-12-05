"""Planned links (CD-81) against a Firestore EMULATOR: A6 under simultaneous saves for the ``plan`` link request, and
simultaneous resolves that make places (one key, one link per place).

**An emulator is not Firestore**: nothing here is evidence of a real Firestore's behaviour. Skipped unless
``FIRESTORE_EMULATOR_HOST`` names this machine (see ``test_rc3_step3_store_emulator.py``); each test has a ``demo-``
project of its own. Slow: run only under the heavy-test lock. A run that skips proves nothing.
"""

from __future__ import annotations

import asyncio

import pytest

from app.core import rc3_step3_resolver as resolver
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_planned_links import IMPORTER, PLACES_1, plan_body
from tests.test_rc3_step3_store_emulator import LOCAL, episode_now, link_body, make_client, no_wait
from tests.test_rc3_step3_store_plan import PROJECT

pytestmark = [pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)"),
              pytest.mark.slow,
              pytest.mark.xfail(strict=True, reason="CD-81 planned links: expected values sealed before the code")]

C_OLD = [{"name": "", "type": "CHARACTER", "role": None, "from": "script", "ids": [{"id": "C_OLD", "ageCategory": None}]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("plans", [2, 6])
async def test_a6_plans_at_once_that_would_give_one_id_to_several_records_leave_one(plans):
    """Several ``plan`` requests at once, each giving the older ID ``C_OLD`` to one of the three people (some to the same
    one). They meet at the guard: exactly one adds it; a plan for another person is planned again and refused
    (``ID_CONFLICT``); a plan for the same person and state finds it held and adds nothing. No ID is held twice."""
    client = make_client()
    store = S.Rc3Step3Store(client, sleep=no_wait)
    made = await store.submit_links(link_body("resolve", 1, qa.RUN_1), root=PROJECT, by=resolver.RESOLVER)
    assert made.outcome == S.WRITTEN
    episode = await episode_now(client)
    people = sorted(k for i, k in episode.ids.items() if i.startswith("C_"))
    bodies = []
    for n in range(plans):
        key = people[n % len(people)]
        state = episode.links[key]["ids"][0]["stateKey"]
        bodies.append(plan_body(10 + n, [{"recordKey": key, "ids": [{"id": "C_OLD", "stateKey": state, "from": "script"}]}],
                                C_OLD))
    results = await asyncio.gather(*(store.submit_links(b, root=PROJECT, by=IMPORTER) for b in bodies))
    added = [r for r in results if r.outcome == S.WRITTEN and r.answer["added"] == 1]
    assert len(added) == 1, [(r.outcome, r.code, r.answer) for r in results]
    for result in results:
        assert (result.outcome == S.WRITTEN and result.answer["added"] + result.answer["held"] == 1) or (
            result.outcome, result.code) == (S.REFUSED, "ID_CONFLICT"), (result.outcome, result.code, result.answer)
    episode = await episode_now(client)  # episode_of refuses an ID held twice: reading it is the check
    winner = bodies[results.index(added[0])]["links"][0]["recordKey"]
    assert episode.ids["C_OLD"] == winner
    assert sum(e["id"] == "C_OLD" for link in episode.links.values() for e in link["ids"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("resolves", [2, 4])
async def test_simultaneous_resolves_that_make_places_make_one_link_per_place(resolves):
    """Resolves of one run with places at once (other request IDs): each place gets one key and one link, the same key
    any of them would have made; no ID is held twice."""
    client = make_client()
    store = S.Rc3Step3Store(client, sleep=no_wait)
    results = await asyncio.gather(*(store.submit_links(link_body("resolve", n, PLACES_1), root=PROJECT,
                                                        by=resolver.RESOLVER) for n in range(1, resolves + 1)))
    assert all(r.outcome == S.WRITTEN for r in results), [(r.outcome, r.code) for r in results]
    assert sum(r.answer["places"]["new"] for r in results) == 2
    episode = await episode_now(client)
    project_id = PROJECT.split("/")[1]
    assert set(episode.places) == {resolver.place_key(project_id, "L_KITCHEN", ()), resolver.place_key(project_id, "L_SCHOOL", ())}
    assert episode.ids["L_KITCHEN"] == resolver.place_key(project_id, "L_KITCHEN", ())
    assert len(episode.links) == 4
