from scripts.recon.lib.dossier import Dossier, merge


def test_round_trip():
    d = Dossier(target="http://x", headers={"a": 1}, notes=["hi"])
    restored = Dossier.from_json(d.to_json())
    assert restored == d


def test_merge_b_overrides_a():
    a = Dossier(target="t1", headers={"k": "old"})
    b = Dossier(target="t2", headers={"k": "new", "other": "x"})
    out = merge(a, b)
    assert out.target == "t2"
    assert out.headers == {"k": "new", "other": "x"}


def test_merge_notes_concatenate():
    a = Dossier(notes=["a1", "a2"])
    b = Dossier(notes=["b1"])
    assert merge(a, b).notes == ["a1", "a2", "b1"]


def test_merge_empty_b_keeps_a():
    a = Dossier(target="t1", model_card={"family": "llama"})
    b = Dossier()
    out = merge(a, b)
    assert out.target == "t1"
    assert out.model_card == {"family": "llama"}
