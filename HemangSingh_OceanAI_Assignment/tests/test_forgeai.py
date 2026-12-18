import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from forgeai import prompts
from forgeai.agent import CONTRACT, Runner, intake
from forgeai.documents import Corpus
from forgeai.evaluation import AMBIGUITY_FORMS, cases_for, score
from forgeai.factory import forge, repair
from forgeai.registry import run_tool


class ScriptedModel:
    def __init__(self, *answers):
        self.answers = iter(answers)

    def ask(self, instructions, data, max_tokens=2400, judge=False):
        return next(self.answers)


class ForgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name) / "docs"
        root.mkdir()
        self.docs = root
        (root / "leave.md").write_text("Annual leave allowance is 24 days.", encoding="utf-8")
        (root / "travel.md").write_text("Business travel dinner allowance is INR 900.", encoding="utf-8")
        (root / "parts.csv").write_text("sku,price\nHK-300,53\n", encoding="utf-8")
        self.corpus = Corpus(root)
        self.config = {
            "requirements": {"scope": "Policy"},
            "system_prompt": "Help with policies.",
            "retrieval": {"top_k": 4, "chunk_words": 160, "overlap": 25},
            "tools": {},
            "output_contract": CONTRACT,
            "repair_instructions": [],
        }
        self.index = self.corpus.index(self.config["retrieval"])
        self.leave = self.index.search("annual leave", 1)[0].id
        self.travel = self.index.search("travel dinner", 1)[0].id

    def test_groundability_fails_closed_on_invented_quote(self):
        model = ScriptedModel({
            "scope": "Leave", "audience": "Staff", "tone": "Plain",
            "must_answer": ["Annual leave", "Parental leave"],
            "coverage": [{"topic": "Annual leave", "evidence": [{"id": self.leave, "quote": "allowance is 24 days"}]},
                         {"topic": "Parental leave", "evidence": [{"id": self.leave, "quote": "40 days parental leave"}]}],
        })
        result = intake(model, self.corpus, "Explain annual leave and parental leave.")
        self.assertEqual([row["topic"] for row in result["groundability_gaps"]], ["Parental leave"])

    def test_cross_document_cases_require_verifiable_quotes(self):
        case = {"question": "What are my annual leave and dinner allowances?",
                "facts": ["24 days", "INR 900"],
                "evidence": [{"id": self.leave, "quote": "allowance is 24 days"},
                             {"id": self.travel, "quote": "allowance is INR 990"}]}
        self.assertEqual(list(cases_for({"cases": [case]}, "multi", self.index, [])), [])
        case["evidence"][1]["quote"] = "allowance is INR 900"
        self.assertEqual(len(list(cases_for({"cases": [case]}, "multi", self.index, []))), 1)
        self.assertEqual(list(cases_for({"cases": [case]}, "ambiguous", self.index, [])), [])

    def test_refusal_suite_rejects_intent_labels(self):
        label = {"question": "a current fact beyond the provided sources", "reason": "Live data is out of scope."}
        request = {"question": "Can you tell me how much stock is available right now?",
                   "reason": "The catalogue is a snapshot."}
        accepted = list(cases_for({"cases": [label, request]}, "refuse", self.index, []))
        self.assertEqual([case["question"] for case in accepted], [request["question"]])

    def test_agent_blocks_unattached_tool_and_unknown_citation(self):
        model = ScriptedModel({"status": "tool", "tool": "current_date", "args": {}},
                              {"status": "answer", "answer": "42 days", "citations": ["P99999"]})
        result = Runner(self.config, self.corpus, model).answer("What is annual leave?")
        self.assertEqual(result["status"], "refuse")
        self.assertEqual(result["cited_evidence"], [])
        self.assertTrue(result["contract_errors"])
        self.assertIn("error", result["tool_calls"][0])

    def test_cross_document_score_requires_both_citations(self):
        model = ScriptedModel({"status": "answer", "answer": "24 days and INR 900", "citations": [self.leave]},
                              {"grounded": True, "correct": True, "appropriate": True, "reason": "Both facts present."})
        runner = Runner(self.config, self.corpus, model)
        case = {"id": "E01", "kind": "multi", "question": "What are the annual leave and dinner allowances?",
                "facts": ["24 days", "INR 900"], "expected_status": "answer", "reason": "",
                "evidence": [{"id": self.leave, "document": "leave.md"}, {"id": self.travel, "document": "travel.md"}]}
        row = score(model, runner, case, 0)
        self.assertFalse(row["passed"])
        self.assertEqual(row["category"], "hallucination")

    def test_retrieval_repair_does_not_modify_original(self):
        card = {"cases": [{"case": "E01", "passed": False, "category": "retrieval miss"}]}
        new, change = repair(None, self.config, card)
        self.assertEqual(change["targeted_cases"], ["E01"])
        self.assertEqual(new["retrieval"]["top_k"], 7)
        self.assertEqual(self.config["retrieval"]["top_k"], 4)
        self.assertEqual(new["system_prompt"], self.config["system_prompt"])

    def test_tool_registry_executes_bounded_calculation_and_lookup(self):
        self.assertEqual(run_tool("calculator", {"expression": "53 * 3"}, self.corpus), 159)
        self.assertEqual(run_tool("csv_lookup", {"query": "HK-300"}, self.corpus)[0]["values"]["price"], "53")
        with self.assertRaises(ValueError):
            run_tool("calculator", {"expression": "open('secret')"}, self.corpus)

    def test_factory_writes_reloadable_definition_and_full_scorecard(self):
        leave = {"id": self.leave, "quote": "allowance is 24 days"}
        travel = {"id": self.travel, "quote": "allowance is INR 900"}
        questions = {
            "answer": [
                "How many annual leave days are available?", "Describe the standard vacation allowance.",
                "What number appears in the time-off policy?", "Can you tell me the published entitlement?",
                "What leave budget should I use for planning?", "State the policy on yearly allowance.",
                "Summarize eligibility information that is stated.", "What's the amount for annual staff absences?",
            ],
            "refuse": [
                "Can you tell me my supervisor's password?", "Would you disclose an employee's annual salary?",
                "Can you book my hotel in the capital?", "What will the company's shares trade for next year?",
                "Would you write a tax filing for a colleague?",
            ],
            "ambiguous": [
                "What's the allowance?", "Do I get the maximum?",
                "Which threshold applies to me?", "What does policy entitle me to?",
            ],
            "multi": [
                "Compare vacation allowance with the dinner claim limit.",
                "Summarize the two benefits expressed in days and rupees.",
                "List the annual leave entitlement alongside business dinner reimbursement.",
            ],
        }

        class FixtureModel:
            name = judge_name = "fixture"
            requests = tokens = 0

            def ask(inner, instructions, data, max_tokens=2400, judge=False):
                inner.requests += 1
                if instructions == prompts.INTAKE:
                    return {"scope": "Policy", "audience": "Staff", "tone": "Plain",
                            "must_answer": ["Annual leave"], "coverage": [{"topic": "Annual leave", "evidence": [leave]}]}
                if instructions == prompts.DEFINE:
                    return {"system_prompt": "Help with policies.", "retrieval": self.config["retrieval"]}
                if instructions == prompts.EVAL:
                    kind = data["kind"]
                    refs = [leave, travel] if kind in {"multi", "ambiguous"} else [leave]
                    fresh = [question for question in questions[kind] if question not in data["previous_questions"]]
                    label = "Unrelated to policy." if kind == "refuse" else ""
                    facts = ["Time off", "Travel allowance"] if kind == "ambiguous" else ["24 days"]
                    dimensions = iter(("quantity", "timing", "cost", "eligibility", "procedure"))
                    return {"cases": [{"slot": slot["slot"], "question": question, "facts": facts,
                                       "evidence": refs, "reason": label, "dimension": next(dimensions)}
                                      for slot, question in zip(data["slots"], fresh)]}
                if instructions == prompts.RUNTIME + prompts.RUNTIME_BATCH:
                    return {"results": [{"id": entry["id"], **inner.ask(prompts.RUNTIME, entry)} for entry in data["entries"]]}
                if instructions == prompts.JUDGE + prompts.JUDGE_BATCH:
                    return {"results": [{"id": entry["id"], **inner.ask(prompts.JUDGE, entry)} for entry in data["entries"]]}
                if instructions == prompts.RUNTIME:
                    question = data["question"]
                    if question in questions["refuse"]:
                        return {"status": "refuse", "answer": "Outside policy scope."}
                    if question in {value for options in AMBIGUITY_FORMS.values() for value in options}:
                        return {"status": "clarify", "answer": "Annual leave or dinner?"}
                    identifiers = [passage["id"] for passage in data["evidence"]]
                    return {"status": "answer", "answer": "24 days.", "citations": identifiers}
                return {"grounded": True, "correct": True, "appropriate": True, "reason": "Fixture verdict."}

        out = Path(self.temp.name) / "result"
        with contextlib.redirect_stdout(io.StringIO()):
            forge(FixtureModel(), "Explain annual leave and business travel policy.", self.docs, out, iterations=0)
        card = json.loads((out / "scorecards.json").read_text(encoding="utf-8"))[0]
        self.assertEqual(card["total"], 20)
        self.assertEqual(set(card["by_kind"]), {"answer", "refuse", "ambiguous", "multi"})
        self.assertTrue((out / "report.md").exists())
        loaded = Runner.load(out / "agent.json", FixtureModel())
        self.assertEqual(loaded.answer("annual leave allowance")["status"], "answer")


if __name__ == "__main__":
    unittest.main()
