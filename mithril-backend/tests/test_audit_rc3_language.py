"""#1122: the language audit counts an English project apart and flags the Hangul left in it."""

from types import SimpleNamespace

import pytest

from scripts import audit_rc3_language as audit


class _Snap:
    def __init__(self, doc_id, data, project_id=None, children=None):
        self.id, self._data, self._children = doc_id, data, children or {}
        parent = SimpleNamespace(parent=SimpleNamespace(id=project_id))
        self.reference = SimpleNamespace(parent=parent, collection=lambda name: _Query(self._children.get(name, [])))

    def to_dict(self):
        return self._data


class _Query:
    def __init__(self, snaps):
        self.snaps = snaps

    async def stream(self):
        for snap in self.snaps:
            yield snap


class _Doc:
    def __init__(self, data):
        self.data = data

    async def get(self):
        return _Snap("data", self.data)

    def collection(self, name):
        return SimpleNamespace(document=lambda _id: _Doc(self.data))


class _Projects:
    def __init__(self, glossaries):
        self.glossaries = glossaries

    def where(self, **_):
        return _Query([_Snap(pid, {"outputLanguage": "en"}) for pid in self.glossaries])

    def document(self, project_id):
        return _Doc({"glossary": self.glossaries[project_id]})


class _Db:
    def __init__(self, runs, glossaries):
        self.runs, self.glossaries = runs, glossaries

    def collection_group(self, _name):
        return _Query(self.runs)

    def collection(self, _name):
        return _Projects(self.glossaries)


def _run(project_id, text):
    script = {"scenes": [{"purpose": text, "beats": []}]}
    return _Snap("r", {"script": script, "calls": [{"stage": "rc3_adaptation", "promptVersion": "v4"}]}, project_id)


@pytest.mark.asyncio
async def test_an_english_project_is_counted_apart(monkeypatch, capsys):
    glossary = [{"variants": [{"description": "a tall woman"}, {"description": "키가 큰 여성"}]}]
    db = _Db([_run("en-1", "They argue"), _run("ko-1", "두 사람이 다툰다")], {"en-1": glossary})
    monkeypatch.setattr("app.services.firestore.get_db", lambda: db)

    await audit.audit(verbose=False)

    out = capsys.readouterr().out
    assert "English projects: 1" in out
    korean, english = out.split("English projects: share of Hangul")
    assert "adaptation.scenes.purpose" in korean
    rows = {line.split()[1]: line.split() for line in english.splitlines() if line.startswith(("v4", "glossary"))}
    assert rows["adaptation.scenes.purpose"][2:4] == ["1", "0"]
    assert rows["glossary.variants.description"][2:4] == ["2", "1"]
