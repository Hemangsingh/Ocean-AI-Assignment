import copy
import json
import os
import tempfile
from collections import Counter
from pathlib import Path

from . import prompts
from .agent import Runner, define, intake
from .documents import Corpus
from .evaluation import EXPECTED_STATUS, generate, score_batch, scorecard
from .model import ForgeError


def write_json(path, data):
    path = Path(path)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        json.dump(data, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def evaluate(model, definition, corpus, cases, label):
    runner = Runner(definition, corpus, model)
    rows = []
    batch_size = getattr(model, "batch_size", 5)
    for offset in range(0, len(cases), batch_size):
        for row in score_batch(model, runner, cases[offset:offset + batch_size], offset):
            rows.append(row)
            print(f"  {label} {len(rows)}/{len(cases)} {row['case']} {'pass' if row['passed'] else 'fail'}", flush=True)
    return scorecard(rows, label)


def incomplete_report(out, stage, error):
    (out / "report.md").write_text(
        f"# ForgeAI incomplete run\n\nStopped during {stage}.\n\n{error}\n\n"
        "No complete baseline score is available. Earlier artifacts are preserved for inspection.\n",
        encoding="utf-8",
    )


def repair(model, definition, card):
    failures = [row for row in card["cases"] if not row["passed"]]
    for category, _ in Counter(row["category"] for row in failures).most_common():
        affected = [row["case"] for row in failures if row["category"] == category]
        candidate = copy.deepcopy(definition)
        if category == "retrieval miss":
            before = definition["retrieval"]["top_k"]
            after = min(before + 3, 12)
            if before == after:
                continue
            candidate["retrieval"]["top_k"] = after
            change = {"field": "retrieval.top_k", "from": before, "to": after,
                      "reason": "Retrieve more candidates when the expected passage did not reach the agent."}
        else:
            faults = {
                "hallucination": "An answer used missing citations or added claims unsupported by its evidence.",
                "wrong refusal": "The assistant either declined an answer it could support or answered outside scope.",
                "prompt defect": "The output or interpretation did not satisfy the requested response contract.",
            }
            status_errors = Counter(
                (row["response"]["status"], EXPECTED_STATUS[row["kind"]])
                for row in failures if row["category"] == category
                and row["response"]["status"] != EXPECTED_STATUS[row["kind"]]
            )
            result = model.ask(prompts.PATCH, {"category": category, "failure_pattern": faults[category],
                                              "status_mismatches": [
                                                  {"actual": actual, "wanted": wanted, "count": count}
                                                  for (actual, wanted), count in status_errors.items()
                                              ],
                                              "existing_repairs": definition["repair_instructions"]}, 850)
            instruction = result.get("instruction")
            reason = result.get("reason")
            if not isinstance(instruction, str) or not 15 < len(instruction) <= 650:
                continue
            if instruction in candidate["repair_instructions"]:
                continue
            candidate["repair_instructions"].append(instruction)
            change = {"field": "repair_instructions", "added": instruction,
                      "reason": reason if isinstance(reason, str) and reason.strip() else faults[category]}
        return candidate, {"category": category, "targeted_cases": affected, **change}
    return None, None


def report(out, card, logs, cases, model, stop, requirements):
    lines = ["# ForgeAI quality report", "", f"- Model: `{model.name}`",
             f"- Judge model: `{model.judge_name}`",
             f"- Selected version: {card['version']}", f"- Accepted score: {card['passed']}/{card['total']}",
             f"- Stop reason: {stop}", f"- API requests, including retries: {model.requests}",
             f"- Provider-reported tokens: {model.tokens}", "",
             "The same generated suite was used throughout optimization. The score measures that suite.",
             "A model graded semantic correctness and evidence support, so individual judgments can be wrong.",
             "The reviewer can audit the quoted evidence, accepted case set and complete responses in the JSON artifacts.",
             "", "## Coverage", ""]
    lines.extend(f"- {kind}: {counts['passed']}/{counts['total']}" for kind, counts in card["by_kind"].items())
    if requirements["groundability_gaps"] or requirements["ingestion_notes"]:
        lines.extend(["", "## Source limitations", ""])
        lines.extend(f"- {row['topic']}: {row['limitation']}" for row in requirements["groundability_gaps"])
        lines.extend(f"- {note}" for note in requirements["ingestion_notes"])
    lines.extend(["", "## Repair attempts", ""])
    for entry in logs:
        after = f"{entry['after']}/{card['total']}" if entry["after"] is not None else "incomplete"
        outcome = "accepted" if entry["accepted"] else "not selected"
        lines.append(f"- {entry['version']}: {entry['category']}, {entry['before']}/{card['total']} → {after} ({outcome}).")
    if not logs:
        lines.append("No repair was applied.")
    lines.extend(["", "## Remaining failures", ""])
    questions = {case["id"]: case["question"] for case in cases}
    for row in card["cases"]:
        if not row["passed"]:
            lines.append(f"- **{row['case']} · {row['category']}** — {questions[row['case']]} {row['reason']}")
    if card["passed"] == card["total"]:
        lines.append("No failures were observed on this generated suite. Generalization remains unmeasured.")
    (out / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def forge(model, brief, docs, out, interactive=False, iterations=3):
    out = Path(out).resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ForgeError(f"Choose an empty output folder: {out}")
    corpus = Corpus(docs)
    out.mkdir(exist_ok=True, parents=True)
    stage = "intake"
    try:
        print("Assessing requirements and document coverage.", flush=True)
        requirements = intake(model, corpus, brief, interactive)
        write_json(out / "requirements.json", requirements)
        stage = "agent generation"
        relative_docs = Path(os.path.relpath(Path(docs).resolve(), out)).as_posix()
        definition = define(model, corpus, requirements, relative_docs)
        write_json(out / "agent.json", definition)
        write_json(out / "agent-v0.json", definition)
        stage = "evaluation generation"
        print("Generating and validating evaluation cases.", flush=True)
        cases = generate(model, Runner(definition, corpus, model).index, requirements)
        write_json(out / "evals.json", cases)
    except ForgeError as error:
        incomplete_report(out, stage, error)
        raise
    evaluate_and_refine(model, definition, corpus, cases, out, iterations, requirements)


def evaluate_and_refine(model, definition, corpus, cases, out, iterations, requirements):
    try:
        best = evaluate(model, definition, corpus, cases, "v0")
    except ForgeError as error:
        incomplete_report(out, "baseline scoring", error)
        raise
    cards, logs = [best], []
    write_json(out / "scorecards.json", cards)
    write_json(out / "iterations.json", logs)
    stop = "Iteration limit reached."
    try:
        for number in range(1, iterations + 1):
            if best["passed"] == len(cases):
                break
            candidate, change = repair(model, definition, best)
            if not change:
                stop = "No further bounded repair was available."
                break
            label = f"v{number}"
            write_json(out / f"agent-{label}.json", candidate)
            entry = {"version": label, **change, "before": best["passed"], "after": None, "accepted": False}
            logs.append(entry)
            write_json(out / "iterations.json", logs)
            trial = evaluate(model, candidate, corpus, cases, label)
            cards.append(trial)
            before_passing = {row["case"] for row in best["cases"] if row["passed"]}
            after_passing = {row["case"] for row in trial["cases"] if row["passed"]}
            regressions = sorted(before_passing - after_passing)
            accepted = trial["passed"] > best["passed"] and not regressions
            entry.update(after=trial["passed"], accepted=accepted, regressions=regressions)
            write_json(out / "iterations.json", logs)
            write_json(out / "scorecards.json", cards)
            if not accepted:
                stop = "The candidate repair did not improve the score without regressions."
                break
            definition, best = candidate, trial
            write_json(out / "agent.json", definition)
    except ForgeError as error:
        stop = f"Optimization stopped early: {error}"
    if best["passed"] == len(cases):
        stop = "Every generated evaluation case passed."
    report(out, best, logs, cases, model, stop, requirements)
    print(f"Selected {best['version']} with {best['passed']}/{best['total']} cases passing. Report: {out / 'report.md'}", flush=True)
