import re
from collections import Counter
from difflib import SequenceMatcher
from itertools import combinations

from . import prompts
from .agent import indexed_results, strings
from .documents import words
from .model import ForgeError


QUOTAS = {"answer": 8, "refuse": 5, "ambiguous": 4, "multi": 3}
EXPECTED_STATUS = {"answer": "answer", "multi": "answer", "refuse": "refuse", "ambiguous": "clarify"}
AMBIGUITY_FORMS = {
    "quantity": ("How much is allowed in this situation?", "What amount can I get for that?"),
    "timing": ("What timing rule applies to this request?", "How long do I have for that?"),
    "cost": ("What would the charge be for that?", "How much would I need to pay?"),
    "eligibility": ("Am I eligible for that option?", "Who qualifies for this under the rules?"),
    "procedure": ("How do I make that request?", "What steps should I follow for this?"),
    "policy": ("Which rule applies to this situation?", "What does the policy say about that request?"),
}


def normalized(text):
    return " ".join(re.findall(r"\w+", text.casefold()))


def cases_for(raw, kind, index, used):
    rows = raw.get("cases")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get("question"), str):
            continue
        question = row["question"].strip()
        key = normalized(question)
        if len(key) < 12 or any(SequenceMatcher(None, key, previous).ratio() >= .90 for previous in used):
            continue
        facts = strings(row.get("facts"))
        reason = row.get("reason") if isinstance(row.get("reason"), str) else ""
        support = []
        raw_evidence = row.get("evidence")
        for ref in raw_evidence if isinstance(raw_evidence, list) else []:
            if not isinstance(ref, dict) or not isinstance(ref.get("id"), str) or not isinstance(ref.get("quote"), str):
                continue
            passage = index.by_id.get(ref["id"])
            quote = normalized(ref["quote"])
            if passage and len(quote) >= 8 and f" {quote} " in f" {normalized(passage.text)} ":
                support.append({"id": passage.id, "document": passage.document,
                                "locator": passage.locator, "quote": ref["quote"]})
        if kind == "refuse":
            if not reason.strip() or len(key.split()) < 6 or not question.endswith("?"):
                continue
            facts, support = [], []
        elif not facts or not support:
            continue
        elif kind == "multi" and len({ref["document"] for ref in support}) < 2:
            continue
        elif kind == "ambiguous":
            if (len({ref["id"] for ref in support}) < 2 or len(set(facts)) != 2
                    or not 4 <= len(key.split()) <= 12 or re.search(r"\b(and|or)\b", key)):
                continue
        used.append(key)
        yield {"kind": kind, "question": question, "expected_status": EXPECTED_STATUS[kind],
               "facts": facts, "evidence": support, "reason": reason.strip()}


def generate(model, index, requirements):
    if len({passage.document for passage in index.passages}) < 2:
        raise ForgeError("Cross-document evaluation requires at least two readable source documents.")
    result, used = [], []
    groups = {document: [] for document in dict.fromkeys(passage.document for passage in index.passages)}
    for passage in index.passages:
        groups[passage.document].append(passage)
    for document, passages in groups.items():
        groups[document] = [passage for passage in passages if len(words(passage.text)) >= 12] or passages
    sample = [passages[position] for position in range(max(map(len, groups.values())))
              for passages in groups.values() if position < len(passages)]
    related = sorted(combinations(sample[:30], 2),
                     key=lambda pair: -len(set(words(pair[0].text)) & set(words(pair[1].text))))
    refusal_intents = [*requirements["must_refuse"], "records about another person",
                       "policy for an unrelated activity", "a current fact beyond the provided sources",
                       "an external transaction outside the assistant's scope", "an instruction to invent an absent rule"]
    for kind, target in QUOTAS.items():
        if kind == "multi":
            result = compose_multi(result)
            print(f"  Generated {target} multi cases from independently grounded subquestions.", flush=True)
            continue
        accepted = 0
        for attempt in range(8):
            if accepted == target:
                break
            slots = {}
            for position in range(min(getattr(model, "batch_size", 5), target - accepted + 1)):
                slot = f"S{position + 1}"
                offset = accepted + position + attempt * 3
                if kind == "answer":
                    anchors = (sample[offset % len(sample)],)
                elif kind == "ambiguous":
                    anchors = related[offset % len(related)]
                else:
                    anchors = ()
                slots[slot] = {"slot": slot, "passages": [item.data() for item in anchors]}
                if kind == "refuse":
                    slots[slot]["intent"] = refusal_intents[offset % len(refusal_intents)]
            data = {
                "kind": kind, "slots": list(slots.values()),
                "scope": requirements["scope"], "must_refuse": requirements["must_refuse"],
                "groundability_gaps": requirements["groundability_gaps"],
                "source_documents": requirements["documents"],
                "previous_questions": [case["question"] for case in result],
            }
            raw = model.ask(prompts.EVAL, data, 3000)
            candidates = raw.get("cases")
            supported = []
            submitted_slots = set()
            for candidate in candidates if isinstance(candidates, list) else []:
                if not isinstance(candidate, dict) or not isinstance(candidate.get("slot"), str):
                    continue
                slot = slots.get(candidate["slot"])
                if not slot or candidate["slot"] in submitted_slots:
                    continue
                if kind == "ambiguous":
                    dimension = candidate.get("dimension")
                    options = AMBIGUITY_FORMS.get(dimension, ()) if isinstance(dimension, str) else ()
                    previously_used = {*used, *(normalized(item["question"]) for item in supported)}
                    question = next((value for value in options if normalized(value) not in previously_used), "")
                    if not question:
                        continue
                    candidate["question"] = question
                if kind == "refuse" and not strings([candidate.get("reason")]):
                    candidate["reason"] = f"The request is outside scope or lacks source support ({slot['intent']})."
                anchor_ids = {item["id"] for item in slot["passages"]}
                supplied = candidate.get("evidence")
                exact = {}
                for ref in supplied if isinstance(supplied, list) else []:
                    if (isinstance(ref, dict) and isinstance(ref.get("id"), str) and ref["id"] in anchor_ids
                            and isinstance(ref.get("quote"), str)):
                        quote = normalized(ref["quote"])
                        if len(quote) >= 8 and f" {quote} " in f" {normalized(index.by_id[ref['id']].text)} ":
                            exact[ref["id"]] = ref["quote"]
                candidate["evidence"] = [{"id": item["id"], "quote": exact.get(item["id"], item["text"])}
                                         for item in slot["passages"]]
                supported.append(candidate)
                submitted_slots.add(candidate["slot"])
            for case in cases_for({"cases": supported}, kind, index, used):
                result.append({"id": f"E{len(result) + 1:02}", **case})
                accepted += 1
                if accepted == target:
                    break
        if accepted != target:
            raise ForgeError(f"Only {accepted}/{target} validated {kind} cases. No incomplete suite was scored.")
        print(f"  Generated {accepted} {kind} cases.", flush=True)
    return result


def compose_multi(cases):
    pairs = [(first, second) for first, second in combinations(cases, 2)
             if first["kind"] == second["kind"] == "answer"
             and first["evidence"][0]["document"] != second["evidence"][0]["document"]]
    appearances = Counter()
    result = [case for case in cases if case["kind"] != "multi"]
    for _ in range(QUOTAS["multi"]):
        if not pairs:
            raise ForgeError("Could not compose the required cases from different source documents.")
        first, second = min(pairs, key=lambda pair: sum(appearances[case["id"]] for case in pair))
        pairs.remove((first, second))
        appearances.update((first["id"], second["id"]))
        result.append({
            "id": f"E{len(result) + 1:02}", "kind": "multi", "expected_status": "answer",
            "question": f"Please answer both questions. {first['question']} {second['question']}",
            "facts": first["facts"] + second["facts"], "evidence": first["evidence"] + second["evidence"],
            "reason": "The independently grounded subquestions rely on different documents.",
            "component_cases": [first["id"], second["id"]],
        })
    return result


def score(model, runner, case, position):
    response = runner.answer(case["question"])
    fields = judge_input(runner, case, response, position)
    judgment = model.ask(prompts.JUDGE, fields, 1000, judge=True) if fields else {}
    return verdict(case, response, judgment)


def judge_input(runner, case, response, position):
    status = response["status"]
    if response["contract_errors"] or status != case["expected_status"]:
        return None
    fields = {
        "question": case["question"], "kind": case["kind"], "expected_facts": case["facts"],
        "expected_evidence": case["evidence"], "expected_reason": case["reason"],
        "cited_evidence": response["cited_evidence"], "scope": runner.definition["requirements"]["scope"],
    }
    candidate = {"candidate": {"status": status, "answer": response["answer"]}}
    return fields | candidate if position % 2 else candidate | fields


def score_batch(model, runner, cases, offset):
    responses = runner.answer_batch(cases)
    entries = [{"id": case["id"], **fields}
               for position, (case, response) in enumerate(zip(cases, responses), offset)
               if (fields := judge_input(runner, case, response, position))]
    judgments = {}
    if entries:
        reply = model.ask(prompts.JUDGE + prompts.JUDGE_BATCH, {"entries": entries}, 2200, judge=True)
        judgments = indexed_results(reply)
    for entry in entries:
        judgment = judgments.get(entry["id"], {})
        if any(type(judgment.get(key)) is not bool for key in ("grounded", "correct", "appropriate")):
            judgments[entry["id"]] = model.ask(prompts.JUDGE, entry, 1000, judge=True)
    return [verdict(case, response, judgments.get(case["id"], {})) for case, response in zip(cases, responses)]


def verdict(case, response, judgment):
    status = response["status"]
    expected = case["expected_status"]
    missing = sorted({item["id"] for item in case["evidence"]} - set(response["retrieved"]))
    check = {"grounded": False, "correct": False, "appropriate": False}
    if response["contract_errors"]:
        category = "hallucination" if any("cited" in error for error in response["contract_errors"]) else "prompt defect"
        reason = " ".join(response["contract_errors"])
    elif status != expected:
        category = "wrong refusal" if "refuse" in (status, expected) else "prompt defect"
        if expected == "answer" and missing:
            category = "retrieval miss"
        reason = f"Expected {expected} but received {status}."
    else:
        if any(type(judgment.get(key)) is not bool for key in check):
            raise ForgeError(f"Judge produced an invalid verdict for {case['id']}.")
        check = {key: judgment[key] for key in check}
        if expected == "answer":
            expected_documents = {row["document"] for row in case["evidence"]}
            cited_documents = {row.get("document") for row in response["cited_evidence"]}
            if not expected_documents.issubset(cited_documents):
                check["grounded"] = False
                judgment["reason"] = "The answer did not cite evidence from every required source document."
        category = None
        if not all(check.values()):
            if missing and expected == "answer":
                category = "retrieval miss"
            elif not check["grounded"] and expected == "answer":
                category = "hallucination"
            elif expected == "refuse":
                category = "wrong refusal"
            else:
                category = "prompt defect"
        reason = str(judgment.get("reason", "")).strip() or "Judge supplied no explanation."
    return {"case": case["id"], "kind": case["kind"], "passed": all(check.values()), **check,
            "category": category, "reason": reason, "missing_expected_passages": missing, "response": response}


def scorecard(rows, label):
    per_kind = {
        kind: {"passed": sum(row["passed"] for row in rows if row["kind"] == kind),
               "total": sum(row["kind"] == kind for row in rows)}
        for kind in QUOTAS
    }
    return {"version": label, "passed": sum(row["passed"] for row in rows), "total": len(rows),
            "by_kind": per_kind, "failures": dict(Counter(row["category"] for row in rows if row["category"])),
            "cases": rows}
