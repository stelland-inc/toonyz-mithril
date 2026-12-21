"""CD-109 mutation remediation (2026-12-09), frame handler (``rc3_frame_generation``): the switched-on keyframe request
pinned whole, and each CD-109 branch of the handler from both sides.

The targeted campaign on ``9ec446682`` left survivors on the lines CD-109 wrote in ``process_rc3_frame``,
``_with_cd109`` and ``_outside_picture``. ``tests/test_cd109_step5_request.py`` asserts what each fix must say; this
file adds what it must not change:

- ``ON``: the SHA-256 of every switched-on keyframe record (each image request, the stored STAGING, sent prompt,
  references, identity choice, spec check, SET placement, env trace, the questions asked) per shot and case of
  ``tests/test_cd109_off_baseline.py``, recorded on ``d3364b308`` with ``CD109_MUT_FRAME_WRITE=1`` (printed, then
  pasted here); a change to any of them is a change to what CD-109 sends;
- the branches the scene's cases never reach: ``_outside_picture`` and ``_with_cd109`` alone, the approved room's swing
  record and its ``DOOR_SWING`` reset when the room read fails, the threshold SET with the approved room, the edge
  read of ``face_hidden_ids`` with the hidden-face switches off.

Synthetic data only (CD-106's scene; Mina and Jun). Offline and $0.
"""

from __future__ import annotations

import copy
import os
from types import SimpleNamespace

import pytest

from app.core import rc3_approved_room_text as room_text
from app.core import rc3_env_trace, rc3_reference_budget
from app.core import rc3_handoff_carry as carry
from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_off_baseline import SHOTS
from tests.test_cd109_off_baseline import CASES, _frame_record, _hash, run_keyframe

WRITE = os.environ.get("CD109_MUT_FRAME_WRITE")

# Recorded on d3364b308 (CD-109 + spot-check note 1), PYTHONHASHSEED 0; the same under 1 and 12345.
ON: dict[str, str] = {
    "S02_SH01 approved": "b0f9068d5ed990dab2d103fbbd5af09f3631da33d407c1a2ee9ad2b3ccef8ee4",
    "S02_SH01 cards": "669901842795891278441da59ca424fd1e9152cdca21893e9af0d1d584ef4037",
    "S02_SH01 demo": "630c1dd2fd288ce183cad836806523eae12af14ddfbbb4d047d5585d5d8aae70",
    "S02_SH01 demo_carry_off": "fbb10886d5ec753d47c84c808fbe7aa7b7075767bcd3e37bbac28b5cd59caded",
    "S02_SH01 identity": "423e51d78cb581d069f52352430bbfcedf86c027f53b2ff8bbe37b632b634128",
    "S02_SH01 v:crops_cards": "355dce4e62c15ad232a1d5de3386ca472595638f3b01d4dcddd8a741b76299e7",
    "S02_SH01 v:facts_none": "b3453220ba697b617b1701b46fe8110db027d4c3a5ead4d7740f93355c642b6f",
    "S02_SH01 v:fixes_off": "f55f950b952fdeccb692180e4f182a5521449696a29a086658fcbb7bcfe67143",
    "S02_SH01 v:hidden_rules_only": "e1dce6d974b4c6789c292275527c919dd449e62443cbda0c4968d934c5eb8243",
    "S02_SH01 v:rules_off": "a811d34887c7a8143c9c336fc4f72357d74826f29ac71bbc5c846210b71b8f74",
    "S02_SH01 v:sets_off": "1f9be3dda86bb429219c3988cc39d4b5e8855e9aae9c65357d9f242faf3971c9",
    "S02_SH01 v:spec_off": "98d5182037de5f6790d094cecad312ace49c03c131e28d555e0f8bfce85847cc",
    "S02_SH02 approved": "ac554f7cfab537bbf91403f942c87712417eb9aec9daac661520975a46c027ff",
    "S02_SH02 cards": "2f53193168edcb66cf3ce2f8970fa9abcd68f89e46d7fbba4fff38f84c34b8f9",
    "S02_SH02 demo": "dc4c045f45d17107b3e1e9b7e88ff7cd38e1438aee6564e8add0f68ebe508336",
    "S02_SH02 demo_carry_off": "1ab727a72bb3365c2bed904dd38abbdf7847464cc61b56b8139e1af74780c148",
    "S02_SH02 identity": "4cab57e7bef57bef5a71c49db14d9bec4010ba4da8c399ee99de28d43ab9c557",
    "S02_SH02 v:crops_cards": "56db585248061c104b755b05ef390f3ba29c42e937b899015343288e4ce1b8eb",
    "S02_SH02 v:facts_none": "e7d467b1c40b74dc98a398ed37803f27dbc87f4de8f68f6f8d7230ae7225eb14",
    "S02_SH02 v:fixes_off": "c7e83a3336c2620e33b675f66753914312efe62486abd9370d18ea66e9201284",
    "S02_SH02 v:hidden_rules_only": "22a1c3a20ee04be7e9cefa5fedf07e946bac059cadb778c3c037b4c8d73323c8",
    "S02_SH02 v:rules_off": "6fae8394c40890fc5c05682ffde123383d7398ed1575d32f0079f7b72d1f2fcb",
    "S02_SH02 v:sets_off": "86d1636125274fcb7c0bd9e4a0da7bce3c4a7be4a1030dee9c46b617257f0771",
    "S02_SH02 v:spec_off": "4666bd8ea2948a868e4da256774544db5b5d59367bea848d3f45ff8cd495f653",
    "S03_SH01 approved": "f3379e824b33eeadeee4e806ac6c66afcf4c71b927383148aec6f7db47a31348",
    "S03_SH01 cards": "9606c9f4c558ab568c77359b016738a51ce4664e1f1977a6c2bf9afa94793cce",
    "S03_SH01 demo": "c77b4c9ac83124985fe7171882bb83494519bf7302048304194666880a396d0c",
    "S03_SH01 demo_carry_off": "91f5c3a099fce654907c6031fdae3bd55eb4cc723db9d24d9bde992db94a9de9",
    "S03_SH01 identity": "f5d7b306ba62f4922abf061aa80fee34c944a5d722a5b8e6371bebb6d72eee6e",
    "S03_SH01 v:crops_cards": "ee8e4b5caf3a0be35c7d38f184896a4a8226f243c39fffe7e481a12b240eff67",
    "S03_SH01 v:facts_none": "0c21b2a3929e053e35145e4cca6ee32faf8e4e50b37b2b8add357d24619a4ddd",
    "S03_SH01 v:fixes_off": "48bd344db4cded13139956f3128424aa5de4978fb48486f119a8daa84d2d194b",
    "S03_SH01 v:hidden_rules_only": "c4478aa8ed38a7caa01a547825013685fcefa70a98967e0f5583f02407213c50",
    "S03_SH01 v:rules_off": "c591153d2b0a98e211b7c44fc65f64c382fb880137cd29c79fd053f54a482ce6",
    "S03_SH01 v:sets_off": "4cabddf83989311911909df006f4e16ce4f06920069d164af21ebdb368b2b685",
    "S03_SH01 v:spec_off": "722de075a463adea8b2f814e6e89671dd629c830c84a950787ea19ac03e45e94",
    "S03_SH02 approved": "756af6c89ac74da6f105913c1fa4ad6f315626c6125c5ff05362ac5402dffbc1",
    "S03_SH02 cards": "89ddcf5490914472971eb669a11714ab38bb5e1758309a075165181c5dcaa58d",
    "S03_SH02 demo": "d396521df39556b7dfcf49b786d1da76131a10e17bf7c0742c8506fabc0f675f",
    "S03_SH02 demo_carry_off": "11e9dcd1be998aa550f0c2be810969035735feb74af9426d7d64ae718239ea9f",
    "S03_SH02 identity": "a586ce33d1d2889a178ed25ebe1bc477395ef04e141dfe06bcba9829dd224e04",
    "S03_SH02 v:crops_cards": "a2fe5411191a311e91afef0406febd76b389c9612fcd1fcc7d7110176fe3cccf",
    "S03_SH02 v:facts_none": "1c11098f52c671502b0c5d2767921d5eb255724803118afee3919a701c46578f",
    "S03_SH02 v:fixes_off": "c043d12245c25e1b4b1f9cb5502e9d1f7639ee65136028977fd3e19ddfc33061",
    "S03_SH02 v:hidden_rules_only": "6498622669e0affa2fd3b8fe7474ac5ca446e68d13628c9574e825dd6a404a74",
    "S03_SH02 v:rules_off": "2bf5ac51d1e720d9e8f68a1fdd030ded300d31983b531b49294de069b0b90aa9",
    "S03_SH02 v:sets_off": "d3206eaa0f98928fa2adbededa970982468f55b556456185c137fc8d49f6bb0b",
    "S03_SH02 v:spec_off": "6d3147d703ffc0a8787c529b72d7c6a24aff8e3ffc36b56997d7c7e31c7a5ca2",
    "S03_SH03 approved": "6a3e107033d673d63016fc2e4e03443cf44af2446fbe3a143daf51f2d483be3f",
    "S03_SH03 cards": "69448f7623b1790cc288e9d62ce3b07680bd1e88e6ccd2c8bc9129fa87b13963",
    "S03_SH03 demo": "bcdc5c04e026994f45a7ecf1818eb0575d2daa4233f2717586416084122d70e3",
    "S03_SH03 demo_carry_off": "4532685f495acb8d0ea2b939dd48c20bf3eab2bfff64d2d5eff72897d892913a",
    "S03_SH03 identity": "64f9f37f261afb9fe7438ffbd7c83ae00aa701f54fc1cd0d873b976a5a20fd6b",
    "S03_SH03 v:crops_cards": "cf61d33d2516aa03c5631fba8aa6d70d9e1b4a818052500d3e090df8d01039f7",
    "S03_SH03 v:facts_none": "faffdb6669bab0d4628452e554c1ef3599553a02ce04b127cdcab6f6cc9dccf3",
    "S03_SH03 v:fixes_off": "e83a9f34bf23870d95d8dc81138889461a5dc3d619324e3ff69ce40b10c729c4",
    "S03_SH03 v:hidden_rules_only": "61fc35526994c91ab961c737bd1889b80dc08381adcb996a753c30e3c14f8955",
    "S03_SH03 v:rules_off": "e49ab5062f32437acc74dfc27310d8eafa00f48d5efd080a86bea37bd5b10e6c",
    "S03_SH03 v:sets_off": "0dbaf2fd5483e799b4c99051ec70ab5ae645c758e9cea841111d4eed334cb664",
    "S03_SH03 v:spec_off": "65846d3e240356b2732385ba893c7c76906451d04a57e607d73a9b95daa52250",
    "S03_SH04 approved": "adb05cc4b474a3724e879d51bcbbdad0dcc2b265d130aeed8922ca3af2bf82da",
    "S03_SH04 cards": "aeeb9a4a196c1730c1a4271077f98e1022e5b0b69bc0aaf1c4e0990bfc24910b",
    "S03_SH04 demo": "5050da43dc7748ed0a6d5ca756cd6dba2ec58d84d4aa659304ce6159d8a1c686",
    "S03_SH04 demo_carry_off": "22546240eccb8ffc711f3a8e38ffbfe680c266fe69108c5a1455a4f7d53361d7",
    "S03_SH04 identity": "1ca75d9214afbb4df62c74f165f2f69c19c237a74cc32715c324dadb886f6267",
    "S03_SH04 v:crops_cards": "d62bcc26e49049a1bf871938e96fae52194a640e99c2c34bbc115b3dfbf27616",
    "S03_SH04 v:facts_none": "e7c89c81ce5331a0b09195f4e204d0bcc1f2de3ad3c7b149d1c250b120a0622c",
    "S03_SH04 v:fixes_off": "7449b8ca6cfdfa9f52b53314c1d426781fc33fefb3451fd4e706db3d1aa52d04",
    "S03_SH04 v:hidden_rules_only": "d1fe5729baea0d16eb69a0abb1dce0e791207079c4c8cf10afb5d36b62bc1139",
    "S03_SH04 v:rules_off": "188b77df20a3ee933117a2dedf156b422e33f7bbbf0094b145add092746b5a41",
    "S03_SH04 v:sets_off": "849ea3a06a5c3ed4ac83dba823fae2b99253976a7f987694478a662548d9f29a",
    "S03_SH04 v:spec_off": "c99ddeea847a8181795d6496c194d50525bba2922d991e943a0e65b320dd96f0",
    "S03_SH05 approved": "1f8b6a6ce7c01a1c31c3e96ac2af46143e02080d241686bfb463c24b8e1b8090",
    "S03_SH05 cards": "d0f3c40df6a798af075b99fa7df5608546382cc31a06ad4ef2e432cbd80374a0",
    "S03_SH05 demo": "dff8087481150b12cdb2b2f8c4341c3a1d27a0e4983b5442d4638da642022bef",
    "S03_SH05 demo_carry_off": "48412c4b00b25dbbb26477fdb814c8645cec8f96b75ac01dbd4224669e91ec04",
    "S03_SH05 identity": "92acce4eea242e41a947b4e62f299d3c629d03be5fcacc4bb9a6971557fc7049",
    "S03_SH05 v:crops_cards": "b7d20e97f4d5a3a929e093bf4c4d48e5642fe4edb75c3ebb1446aeea30a77df8",
    "S03_SH05 v:facts_none": "039b1a99297701a10cc92d1dcb0a127b0e726b79748bc1372c900f1e8ee0db83",
    "S03_SH05 v:fixes_off": "3c77fdee839dda5bfd9fe1f07bdb0cfbb4abe11ebd47b9ca969ef554184e6d26",
    "S03_SH05 v:hidden_rules_only": "d271d6360296e7e837445f20b1fa026fc0f3115a82f697f838bfed9da57ac461",
    "S03_SH05 v:rules_off": "cc603a5138577e0f179022018458eb2e486660fed3b61a79f5a1982b85fd8e9f",
    "S03_SH05 v:sets_off": "ba2c3bbaac1cfd1afff7bff4f0b5a9e87e097e7e369e285451aa6beeb860eaa4",
    "S03_SH05 v:spec_off": "f23b3f0704549d6b93066c6d4e31fdb381ef511a27df2a5e7b42d79a33b75806",
    "S03_SH06 approved": "27bf186935f179d05687c615607db050c1fd3afbccee713ca18d92810f6adfbf",
    "S03_SH06 cards": "c3e6511b8d90f35ad66941f5b3bd31a1e34021298b51a00bdbf20e80b932595f",
    "S03_SH06 demo": "aeda5eada67955a3c623f3f988db8cd84c2f29898715633a6daa4aee4f311b18",
    "S03_SH06 demo_carry_off": "087f132a1a54a288279dc72b8cca6b7b7d0fd6b7ba8bfb2c0d4713faf2571d05",
    "S03_SH06 identity": "e87e25a32b22a870621a1cae88e4a0b61299c21154c8e0dd768c4b771f5a4931",
    "S03_SH06 v:crops_cards": "23858f9ad2590e82cfa225b58beaa95fea1954b262e88f7b3898b3dc27129d28",
    "S03_SH06 v:facts_none": "ac3cd2e824a175d1b0c137b33182a3960d92ae0589e44269253a8b29520d0362",
    "S03_SH06 v:fixes_off": "526dd7f02f38b612380bb5c1e27baa07d362cf2cb7cc62ee57742b9c06e612f4",
    "S03_SH06 v:hidden_rules_only": "87047d7f7a946a4e604f01a038ed29f07c3e6fa1eed05403a6f2672bd9873bd4",
    "S03_SH06 v:rules_off": "9585c06fbebcd8e3f9f32896288d9db2478ac496118f808f6b5afb7afa762671",
    "S03_SH06 v:sets_off": "0e20e91a9f52999ddf751bb1cd5bb321cd29939ab6b6013b580d735e48757006",
    "S03_SH06 v:spec_off": "fdf3a4a065b8438a50fe7bb37c4572687558a6c8746a6f11b5ad4d6c87817892",
    "S03_SH07 approved": "eab9a52757c6310bc75c1d91150cb7dc22ae8f5ff149f4f15e453e9043ad13ec",
    "S03_SH07 cards": "baa723dd027e95cff9c661308ea0405042302267171154ff07a64a477aa1a600",
    "S03_SH07 demo": "1c245e9cb76fc70babbb7f3254fa1d835c5da3e6880e65ae90138aea3e4db9a4",
    "S03_SH07 demo_carry_off": "dd5a2156f6c6adfa2644ef54dfba03114ba1dc5a2813fc7445f2dfe097cf1a16",
    "S03_SH07 identity": "0f7b42cfb0773950edb139fc74792d1d5774ef380a463fbd7f5b5ba861433101",
    "S03_SH07 v:crops_cards": "e030939fdc08db8ce366c3d1e7aa5108b30e2fd66fbab90e53431e1bf873f74b",
    "S03_SH07 v:facts_none": "7c911c499e4cff94a7f97fd4c772144c94f366aba22d24b20c48b22b1761f71a",
    "S03_SH07 v:fixes_off": "f0f1a0792a191e6f3830cebdd5762e90b986181a4d51683b236776674949cdb0",
    "S03_SH07 v:hidden_rules_only": "baa723dd027e95cff9c661308ea0405042302267171154ff07a64a477aa1a600",
    "S03_SH07 v:rules_off": "0afc1a0d02f48b9afe818fab5b491fd16c109d7cd762f45455a4ea6f8feca1c6",
    "S03_SH07 v:sets_off": "cef96a17e9af134ca4eab56d0c0ee2d7220c958d72e367d46f07b817648ec29f",
    "S03_SH07 v:spec_off": "7bc3572ab06cdedaa600e86d4235c84fd287c11c303bf6a460c6cbb83dd0afcf",
    "S03_SH08 approved": "ab0e7bf84dc9d182d4e30536621a1da0115bb58827584ce32a8dd8c468763183",
    "S03_SH08 cards": "f047e34e1a4125315d821b6780df9367d47305f3c956a25535adc6d7dc7c03c5",
    "S03_SH08 demo": "3def952967269bdf4d959f689dbf826538884a99ef645b337dc568bd1c20cb9f",
    "S03_SH08 demo_carry_off": "fb55d48654dc30921d68ec13ed5145026e7b4f98443378be8070e62bdd326538",
    "S03_SH08 identity": "f0c06cbb440e844afecf9a8b2d6a6a1cf43e5411672ce0e00304bbe22bae6a9e",
    "S03_SH08 v:crops_cards": "28127f0e48fc7dd5590208177148c2ed72973ae9d95dda29d0e32e7587fba6ff",
    "S03_SH08 v:facts_none": "c124b5b3bab6c31c8485f2925f5a732caf2e10a90b8cc70550dd190e054da3b3",
    "S03_SH08 v:fixes_off": "f60964472981b72a2ea3bd7305800ff39b50aa15a7cae7aa30f23ca050af7ab6",
    "S03_SH08 v:hidden_rules_only": "c3409e7b529a5e1322fa0ee4e08f452b2b1bb9ca81c62a61d9cad29a79cc853d",
    "S03_SH08 v:rules_off": "6d0a270465f53260edf157382e15e810aae026350ab4f00232cf0bac2cc6eaf4",
    "S03_SH08 v:sets_off": "6836e98390564d98a3fc6c2382c8e132d904fafb2a734e9a2661b3ee3eea294c",
    "S03_SH08 v:spec_off": "a23af742537df513e2984d625933a09200baebca185932b61e510b20aa8f2e3b",
}


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


# --- the whole switched-on request --------------------------------------------------------------------------------


def _hide_mina_rules_only(monkeypatch, state, handler):
    """The identity parts off and C-01's hidden-face rules on: Mina's face hidden (read by C-01 only)."""
    async def records(project_id):
        return {"C_MINA": {"constraints": [{"kind": "face_hidden"}]}}

    monkeypatch.setattr(handler.settings, "rc4_hidden_face_rules_enabled", True)
    state.runs.list_identity_records = records


def _crops_and_cards(monkeypatch, state, handler):
    from tests.test_cd109_off_baseline import _cards

    monkeypatch.setattr(handler.settings, "rc3_keyframe_consistency_enabled", True)
    _cards(monkeypatch, handler)


def _facts_none(monkeypatch, state, handler):
    monkeypatch.setattr(handler.rc3_handoff_carry, "facts_for_shot", lambda *a, **k: None)


def _switch(name):
    return lambda monkeypatch, state, handler: monkeypatch.setattr(handler.settings, name, False)


# The switched-on variants the five cases do not cover: (base case, prepare).
VARIANTS = {
    "rules_off": ("demo", _switch("rc3_room_rules_enabled")),
    "sets_off": ("demo", _switch("rc3_place_sets_enabled")),
    "spec_off": ("demo", _switch("rc3_shot_spec_enabled")),
    "fixes_off": ("demo", _switch("rc3_keyframe_fixes_enabled")),
    "crops_cards": ("identity", _crops_and_cards),
    "hidden_rules_only": ("cards", _hide_mina_rules_only),
    "facts_none": ("demo", _facts_none),
}
KEYS = [*CASES, *(f"v:{v}" for v in VARIANTS)]


@pytest.mark.asyncio
@pytest.mark.parametrize("key", KEYS)
@pytest.mark.parametrize("shot_id", SHOTS)
async def test_the_switched_on_keyframe_record_is_pinned(monkeypatch, registered, shot_id, key):
    case, prepare = (key, None) if key in CASES else VARIANTS[key[2:]]
    state, asked = await run_keyframe(monkeypatch, shot_id, case, on=True,
                                      prepare=(lambda st, h: prepare(monkeypatch, st, h)) if prepare else None)
    frame = state.runs.frame
    record = _frame_record(state, asked)
    record["partnersError"] = frame.get("partnersError", "absent")
    record["shotSpec"] = frame.get("shotSpec", "absent")
    record["labels"] = [r.reference_labels for r, _ in state.provider.requests]
    digest = _hash(record)
    if WRITE:
        print(f"ON {shot_id} {key} {digest}")
        return
    assert digest == ON[f"{shot_id} {key}"], (shot_id, key)


def test_the_pins_cover_every_shot_and_case():
    if WRITE:
        return
    assert set(ON) == {f"{s} {k}" for s in SHOTS for k in KEYS} and len(ON) == 120


@pytest.mark.asyncio
async def test_the_variants_do_what_they_name(monkeypatch, registered):
    """The pins above are only as good as the variants: each one reaches the branch it is for."""
    from app.core import rc3_places

    async def run(shot_id, key):
        case, prepare = VARIANTS[key]
        state, _asked = await run_keyframe(monkeypatch, shot_id, case, on=True,
                                           prepare=lambda st, h: prepare(monkeypatch, st, h))
        return state.runs.frame

    # rules off: a split shot's threshold neither demotes the picture nor gets the threshold SET
    frame = await run("S03_SH03", "rules_off")
    assert "picture" not in frame["envTrace"]["cd109"] and "roomSet" not in frame
    assert rc3_places.THRESHOLD_SET_RULE not in frame["sentPrompt"]
    # place sets off: no SET_RULE; the keyframe fixes' KEEP_THE_PLACE instead; the outside rule still for the far side
    from app.workers.handlers import rc3_frame_generation as handler

    frame = await run("S03_SH01", "sets_off")
    assert rc3_places.SET_RULE not in frame["sentPrompt"] and handler.KEEP_THE_PLACE in frame["sentPrompt"]
    assert "roomSet" not in frame
    frame = await run("S03_SH06", "sets_off")
    assert rc3_places.OUTSIDE_SET_RULE in frame["sentPrompt"]
    # keyframe fixes off: the outside rule still with place sets on
    frame = await run("S03_SH06", "fixes_off")
    assert rc3_places.OUTSIDE_SET_RULE in frame["sentPrompt"]
    # shot spec off: no spec, no check, and the draw completes
    frame = await run("S03_SH02", "spec_off")
    assert "shotSpec" not in frame and "specCheck" not in frame
    # crops with cards: a crop keeps its crop label, never "X's character sheet"
    state, _asked = await run_keyframe(monkeypatch, "S03_SH01", "identity", on=True,
                                       prepare=lambda st, h: _crops_and_cards(monkeypatch, st, h))
    labels = state.provider.requests[0][0].reference_labels
    assert "Mina's face" in labels and not any(label.endswith("'s character sheet") for label in labels), labels
    # C-01 alone hides the edge partner's face: no image of Mina is sent
    frame = await run("S03_SH02", "hidden_rules_only")
    assert "CHAR:C_MINA" not in [r["assetId"] for r in frame["references"]]
    assert "Mina (only at the frame edge, never the face; hair and outfit only)" in frame["sentPrompt"]
    # no hand-off facts with the switch on: no edge, no LOOK edge line, the draw completes
    frame = await run("S03_SH02", "facts_none")
    assert "only at the frame edge" not in frame["sentPrompt"] and "edge" not in frame["envTrace"].get("cd109", {})


# --- the approved room's read ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_the_approved_room_read_gets_the_sources_and_ids_and_the_swing_is_always_reset(monkeypatch, registered,
                                                                                             on):
    seen = []

    def prepare(state, handler):
        async def keyframe_room_text(project_id, place_records, sources, asset_ids, camera_shadow, spec):
            seen.append((sorted(sources), list(asset_ids), room_text.DOOR_SWING.get()))
            raise RuntimeError("room read failed")

        monkeypatch.setattr(handler.rc3_approved_rooms, "keyframe_room_text", keyframe_room_text)

    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd105_handoff_off_baseline import keyframe_env
    from tests.test_cd109_off_baseline import DEMO_ON, _off

    state, _asked = keyframe_env(monkeypatch, "S02_SH02")
    for name in DEMO_ON:
        monkeypatch.setattr(handler.settings, name, True)
    _off(monkeypatch, handler.settings, on=on)
    monkeypatch.setattr(handler.settings, "rc4_approved_room_text_enabled", True)
    prepare(state, handler)
    sources = sorted(state.runs.direction["assetSources"])
    await handler.process_rc3_frame("frame-1")
    assert seen == [(sources, ["CHAR:C_MINA", "CHAR:C_JUN", "BG:L1"], {} if on else None)]
    assert room_text.DOOR_SWING.get() is None  # reset although the read raised


# --- _outside_picture and _with_cd109 alone ------------------------------------------------------------------------


def _picture(zone_view_of: str | None = None):
    return SimpleNamespace(picture=lambda asset_id, *a: {
        "source": rc3_env_trace.ZONE_VIEW if asset_id == zone_view_of else "direction_pin"})


CLOSED = {"set": {"camera": True, "door": "D"}, "shown": ["o"], "beyond": ["o"],
          "doors": [{"door": "D", "position": "closed", "moves": False}]}
OPENED = {**CLOSED, "doors": [{"door": "D", "position": "open", "moves": False}]}
REFS = [{"assetId": "CHAR:C_JUN", "role": "sheet"}, {"assetId": "BG:L1", "role": "background", "name": "Flat"},
        {"assetId": "BG:L2", "role": "background", "name": "Hall"}]


def test_outside_picture_with_no_background_changes_nothing():
    from app.workers.handlers import rc3_frame_generation as handler

    refs = [{"assetId": "CHAR:C_JUN", "role": "sheet"}]
    for facts, threshold in ((CLOSED, None), (OPENED, None), ({"set": None}, {"door": "D"})):
        out = handler._outside_picture(copy.deepcopy(refs), facts, threshold, _picture())
        assert out == (refs, None) and out[1] is None


def test_outside_picture_reads_the_first_backgrounds_own_picture():
    from app.workers.handlers import rc3_frame_generation as handler

    # the first background is a zone view: kept, by its own asset ID
    assert handler._outside_picture(REFS, OPENED, None, _picture("BG:L1")) == (
        REFS, {"action": "kept", "assetId": "BG:L1", "reason": "zone_view"})
    # another background's zone view does not keep the first
    out, record = handler._outside_picture(REFS, OPENED, None, _picture("BG:L2"))
    assert record == {"action": "demoted", "assetId": "BG:L1", "reason": "camera_outside"}
    assert out[1] == {**REFS[1], rc3_reference_budget.BEHIND_DOOR_MARK: True, "name": carry.BEHIND_DOOR}
    assert out[0] is REFS[0] and out[2] is REFS[2]
    # a zone beyond (no camera outside) and a threshold
    beyond = {**OPENED, "set": {"camera": False, "door": "D"}}
    assert handler._outside_picture(REFS, beyond, None, _picture())[1]["reason"] == "zone_beyond"
    out, record = handler._outside_picture(REFS, {"set": None}, {"door": "D"}, _picture())
    assert record == {"action": "demoted", "assetId": "BG:L1", "reason": "threshold"}
    assert out[1]["name"] == carry.THRESHOLD_PICTURE and out[1][rc3_reference_budget.BEHIND_DOOR_MARK] is True
    assert handler._outside_picture(REFS, {"set": None}, None, _picture()) == (REFS, None)


def test_with_cd109_records_only_what_was_done_and_warns_per_unknown_door():
    from app.workers.handlers import rc3_frame_generation as handler

    trace = {"schema": "s", "warnings": ["W"]}
    assert handler._with_cd109(trace, None, OPENED) is trace
    assert handler._with_cd109(["not a dict"], {}, OPENED) == ["not a dict"]
    out = handler._with_cd109(trace, {"edge": [], "picture": None, "threshold": {"door": "D"}}, OPENED)
    assert out == {"schema": "s", "warnings": ["W", carry.DOOR_SWING_UNKNOWN],
                   "cd109": {"threshold": {"door": "D"}, "swingUnknown": ["D"]}}
    assert trace == {"schema": "s", "warnings": ["W"]}  # a copy
    printed = "- D (pale wood; hinged on the left as seen from inside the room, swings into the room)"
    out = handler._with_cd109({"schema": "s"}, {"edge": ["Mina"]}, OPENED, printed)
    assert out == {"schema": "s", "cd109": {"edge": ["Mina"]}}
    assert handler._with_cd109({"schema": "s"}, {}, CLOSED) == {"schema": "s", "cd109": {}}
