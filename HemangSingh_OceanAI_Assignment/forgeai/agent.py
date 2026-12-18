import json
import re
from collections import defaultdict
from pathlib import Path

from . import prompts
from .model import ForgeError
from .registry import TOOLS, run_tool


CONTRACT = {
    "status": ["answer", "refuse", "clarify"],
    "answer": "Concise user-facing text.",
    "citations": "IDs from retrieved document passages or successful relevant tool results.",
}


def strings(value):
    return [item.strip() for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


def document_sample(index, query, limit=30):
    per_doc = defaultdict(list)
    for passage in index.passages:
        per_doc[passage.document].append(passage)
    candidates = index.search(query, limit)
    balanced = [group[offset] for offset in range(3) for group in per_doc.values() if len(group) > offset]
    unique = {passage.id: passage for passage in balanced[:limit // 2] + candidates + index.passages}
    return [passage.data() for passage in list(unique.values())[:limit]]


def intake(model, corpus, brief, interactive=False):
    index = corpus.index({"chunk_words": 160, "overlap": 25})
    data = {"brief": brief, "documents": document_sample(index, brief), "ingestion_notes": corpus.warnings}
    result = model.ask(prompts.INTAKE, data)
    questions = list(dict.fromkeys(strings(result.get("questions"))))[:5]
    replies = {}
    if interactive:
        for question in questions:
            try:
                replies[question] = input(f"{question}\n> ").strip()
            except EOFError:
                break
        if any(replies.values()):
            result = model.ask(prompts.INTAKE, {**data, "clarifications": replies})
    for key in ("scope", "audience", "tone"):
        if not isinstance(result.get(key), str) or not result[key].strip():
            raise ForgeError(f"Intake did not produce a valid {key}.")
    topics = strings(result.get("must_answer"))
    if not topics:
        raise ForgeError("Intake did not identify any requested topics.")
    coverage = []
    raw = result.get("coverage")
    available_ids = {entry["id"] for entry in data["documents"]}
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict) or row.get("topic") not in topics:
            continue
        evidence = []
        raw_evidence = row.get("evidence")
        for ref in raw_evidence if isinstance(raw_evidence, list) else []:
            if not isinstance(ref, dict) or not isinstance(ref.get("id"), str) or not isinstance(ref.get("quote"), str):
                continue
            key = ref["id"]
            quote = " ".join(ref["quote"].casefold().split())
            if key in available_ids and len(quote) >= 8 and quote in index.by_id[key].text.casefold():
                passage = index.by_id[key]
                evidence.append({"id": key, "document": passage.document, "locator": passage.locator,
                                 "quote": ref["quote"]})
        limitation = str(row.get("limitation") or "").strip()
        coverage.append({"topic": row["topic"], "evidence": evidence, "limitation": limitation or (
            "" if evidence else "Document support was not established. Do not infer an answer.")})
    covered = {entry["topic"] for entry in coverage}
    coverage.extend({"topic": topic, "evidence": [], "limitation": "The intake did not establish document support."}
                    for topic in topics if topic not in covered)
    return {
        "brief": brief, "scope": result["scope"], "audience": result["audience"], "tone": result["tone"],
        "must_answer": topics, "must_refuse": strings(result.get("must_refuse")),
        "coverage": coverage, "groundability_gaps": [
            {"topic": row["topic"], "limitation": row["limitation"]} for row in coverage if row["limitation"]
        ],
        "questions": questions, "clarifications": replies, "assumptions": strings(result.get("assumptions")),
        "documents": sorted({p.document for p in index.passages}), "ingestion_notes": corpus.warnings,
    }


def bounded(value, fallback, low, high):
    return max(low, min(high, value)) if type(value) is int else fallback


def define(model, corpus, requirements, docs_path):
    result = model.ask(prompts.DEFINE, {"requirements": requirements, "registry": TOOLS})
    prompt = result.get("system_prompt")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ForgeError("The agent generator did not produce a system prompt.")
    raw = result.get("retrieval")
    raw = raw if isinstance(raw, dict) else {}
    size = bounded(raw.get("chunk_words"), 160, 80, 240)
    selected = {}
    intent = " ".join([requirements["brief"], *requirements["clarifications"].values()]).lower()
    eligibility = {
        "csv_lookup": bool(corpus.tables),
        "calculator": bool(re.search(r"calculat|arithmetic|line total|subtotal|cost estimate|multiply|convert|total cost|quote", intent)),
        "weather": bool(re.search(r"weather|forecast|live wind|current temperature", intent)),
        "current_date": bool(re.search(r"today|current date|as of now|days until|days remaining", intent)),
    }
    proposed = result.get("tools")
    for item in proposed if isinstance(proposed, list) else []:
        if not isinstance(item, dict):
            continue
        name, need = item.get("name"), item.get("need")
        if isinstance(name, str) and eligibility.get(name) and isinstance(need, str) and need.strip():
            selected[name] = need.strip()
    runtime_requirements = {key: requirements[key] for key in
                            ("scope", "audience", "tone", "must_answer", "must_refuse", "groundability_gaps", "assumptions")}
    return {"version": 1, "documents": docs_path, "system_prompt": prompt, "requirements": runtime_requirements,
            "retrieval": {"top_k": bounded(raw.get("top_k"), 6, 4, 9), "chunk_words": size,
                          "overlap": bounded(raw.get("overlap"), 25, 0, size // 3)},
            "tools": selected, "output_contract": CONTRACT, "repair_instructions": []}


class Runner:
    def __init__(self, definition, corpus, model):
        self.definition = definition
        self.corpus = corpus
        self.model = model
        self.index = corpus.index(definition["retrieval"])

    @classmethod
    def load(cls, path, model, docs=None):
        from .documents import Corpus
        path = Path(path)
        definition = json.loads(path.read_text(encoding="utf-8"))
        if definition.get("version") != 1:
            raise ForgeError("Unsupported agent definition version.")
        return cls(definition, Corpus(docs or path.parent / definition["documents"]), model)

    def answer(self, question, context=None):
        context = context or []
        retrieved, data = self.prepare(question, context)
        return self.finish(retrieved, data, self.model.ask(prompts.RUNTIME, data, 1300))

    def prepare(self, question, context):
        config = self.definition
        query = " ".join([entry["question"] for entry in context[-2:]] + [question])
        retrieved = self.index.search(query, config["retrieval"]["top_k"])
        permitted = {name: TOOLS[name] for name in config["tools"] if name in TOOLS}
        data = {
            "question": question, "conversation": context[-2:], "configuration": config["requirements"],
            "system_prompt": config["system_prompt"], "repairs": config["repair_instructions"],
            "available_tools": permitted, "evidence": [passage.data() for passage in retrieved],
            "output_contract": config["output_contract"], "tool_results": [],
        }
        return retrieved, data

    def answer_batch(self, cases):
        if len(cases) == 1:
            return [self.answer(cases[0]["question"])]
        prepared = [self.prepare(case["question"], []) for case in cases]
        shared = {key: value for key, value in prepared[0][1].items() if key not in {"question", "evidence"}}
        batch = {"configuration": shared, "entries": [
            {"id": case["id"], "question": data["question"], "evidence": data["evidence"]}
            for case, (_, data) in zip(cases, prepared)
        ]}
        reply = self.model.ask(prompts.RUNTIME + prompts.RUNTIME_BATCH, batch, 3000)
        resolved = indexed_results(reply)
        results = []
        for case, (retrieved, data) in zip(cases, prepared):
            decision = resolved.get(case["id"])
            results.append(self.finish(retrieved, data, decision) if decision else self.answer(case["question"]))
        return results

    def finish(self, retrieved, data, decision):
        evidence = {passage.id: passage.data() for passage in retrieved}
        tool_calls = data["tool_results"]
        for _ in range(2):
            if decision.get("status") != "tool":
                break
            name, args = decision.get("tool"), decision.get("args")
            if not isinstance(name, str) or name not in data["available_tools"] or not isinstance(args, dict):
                tool_calls.append({"error": "Tool unavailable or invalid arguments."})
            else:
                try:
                    value = run_tool(name, args, self.corpus)
                    tool = {"id": f"T{len(tool_calls) + 1}", "tool": name, "args": args, "result": value}
                    tool_calls.append(tool)
                    if name != "csv_lookup" or value:
                        evidence[tool["id"]] = tool
                except (ValueError, KeyError, TypeError, AttributeError, ArithmeticError, OSError, SyntaxError):
                    tool_calls.append({"tool": name, "error": "Tool could not complete the requested operation."})
            decision = self.model.ask(prompts.RUNTIME, data, 1300)
        status, answer = decision.get("status"), decision.get("answer")
        citations = list(dict.fromkeys(strings(decision.get("citations"))))
        errors = []
        if status not in CONTRACT["status"] or not isinstance(answer, str) or not answer.strip():
            errors.append("Response did not match the output contract.")
        if any(key not in evidence for key in citations):
            errors.append("Response cited unavailable evidence.")
        if status == "answer" and not citations:
            errors.append("Response supplied no citations.")
        if errors:
            answer = "I couldn't verify a response from the available evidence."
            status, citations = "refuse", []
        return {"status": status, "answer": answer, "citations": citations,
                "retrieved": [passage.id for passage in retrieved], "tool_calls": tool_calls,
                "cited_evidence": [evidence[key] for key in citations], "contract_errors": errors}


def indexed_results(reply):
    rows = reply.get("results")
    return {row["id"]: row for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)} if isinstance(rows, list) else {}
