import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from forgeai.documents import Corpus
from forgeai.evaluation import QUOTAS, normalized


for arg in sys.argv[1:]:
    root = Path(arg).resolve()

    def load(name):
        return json.loads((root / name).read_text(encoding="utf-8"))

    definition = load("agent.json")
    index = Corpus(root / definition["documents"]).index(definition["retrieval"])
    cases = load("evals.json")
    assert dict(Counter(row["kind"] for row in cases)) == QUOTAS
    assert len({case["id"] for case in cases}) == len(cases)
    for case in cases:
        for ref in case["evidence"]:
            source = index.by_id[ref["id"]]
            assert source.document == ref["document"]
            assert source.locator == ref["locator"]
            assert f" {normalized(ref['quote'])} " in f" {normalized(source.text)} "
        if case["kind"] == "multi":
            assert len({ref["document"] for ref in case["evidence"]}) >= 2
    cards = {card["version"]: card for card in load("scorecards.json")}
    selected = "v0"
    assert cards
    for label, card in cards.items():
        assert [row["case"] for row in card["cases"]] == [case["id"] for case in cases]
        assert card["total"] == len(cases)
        assert card["passed"] == sum(row["passed"] for row in card["cases"])
        print(root.name, label, f"{card['passed']}/{card['total']}", card["failures"])
    for entry in load("iterations.json"):
        if entry["after"] is not None:
            assert entry["after"] == cards[entry["version"]]["passed"]
        if entry["accepted"]:
            assert entry["before"] == cards[selected]["passed"]
            assert entry["after"] > entry["before"] and not entry["regressions"]
            selected = entry["version"]
    assert definition == load(f"agent-{selected}.json")
    assert f"{cards[selected]['passed']}/{len(cases)}" in (root / "report.md").read_text(encoding="utf-8")
    print("Selected:", selected, "Tools:", ", ".join(definition["tools"]) or "(none)")
