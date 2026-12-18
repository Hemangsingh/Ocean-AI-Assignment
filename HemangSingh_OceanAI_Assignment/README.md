# ForgeAI

ForgeAI builds a runnable document-grounded assistant from a one-paragraph brief
and a document folder. It generates a test suite, diagnoses failures, tries bounded
repairs, and saves evidence that can be checked case by case.

## Setup

Use Python 3.11 or later. Run commands from the repository root in the VS Code terminal.
For text input, Python's standard library is enough. For searchable PDFs, install
the one optional dependency into the project directory.

```powershell
python -m pip install --no-cache-dir --target .deps -r requirements.txt
```

Create `.env` from `.env.example` and fill in `GROQ_API_KEY` locally. The default
uses the hosted `openai/gpt-oss-20b` model through Groq. You can configure a different
OpenAI-compatible endpoint with `FORGE_BASE_URL`, `FORGE_MODEL` and `FORGE_API_KEY`.
The optional `FORGE_JUDGE_MODEL` selects an independent judge model on the same
provider. Keep credentials out of the repository. A hosted endpoint receives the
brief and selected passages, so use documents authorized for that endpoint.

```powershell
python -m forgeai doctor
python -m unittest discover -s tests -v
```

## Run the two demos

See the [committed demo evidence](evidence/README.md) for the recorded scores,
chat checks, and limits of the evaluation.

The source documents are synthetic. The factory generates the test cases itself.
Each command takes an empty output directory and prints case-by-case progress.
The build is unattended by default. Add `--interactive` to answer a maximum of
five intake questions. The CLI limits repair attempts to three and bounds model
requests, including retries, with `--max-requests`.
Evaluation batches independent answers and judgments to conserve API requests.
Every case still has its own retrieved context, response and verdict in the scorecard.
The chat CLI sends one question at a time.

```powershell
python -m forgeai build --brief demos/hr/brief.txt --docs demos/hr/docs --out evidence/hr
python -m forgeai build --brief demos/procurement/brief.txt --docs demos/procurement/docs --out evidence/procurement
python -m forgeai chat --agent evidence/procurement/agent.json --question "What is the unit price for SKU HK-300?"
python -m forgeai chat --agent evidence/hr/agent.json
```

Use another empty output folder for repeat runs. For the review, swap in the
unseen brief and document folder. The demo inputs are independent of the source
code. The open model, retrieval and prompts are identical for demo and unseen runs.

```powershell
python -m forgeai build --brief work/review/brief.txt --docs work/review/docs --out work/review-result
python -m forgeai chat --agent work/review-result/agent.json
```

## Inspect a run

| Artifact | Contents |
|---|---|
| `requirements.json` | Interview questions, clarifications, scope, auditable source coverage and gaps |
| `agent.json` | Selected runnable configuration, tool allowlist and output contract |
| `agent-v*.json` | Initial and candidate definitions |
| `evals.json` | Frozen generated suite, atomic expected facts and verbatim source quotes |
| `scorecards.json` | Initial and candidate scores, per-case outcomes, citations and retrieved passages |
| `iterations.json` | Targeted patch, addressed case IDs, before/after scores and regressions |
| `report.md` | Selected pass rate, remaining failures, request usage and stopping reason |

Text and Markdown are split by paragraphs, CSVs by record, and PDFs by page.
The generation prompts live in `forgeai/prompts.py`. Input formats are UTF-8
TXT, Markdown, CSV, and searchable PDF. The PDF loader does not perform OCR.
Use at least two readable source files for the required cross-document test class.
A folder with insufficient evidence fails during suite generation with an explicit error.

The judge checks specific facts, evidence support and status. Code verifies source
quotes, citation IDs, expected status and source-document coverage. The judge sees
each response alone, without run version or candidate identity, and response
placement alternates across the suite. The run may return a lower score if the
judge is inconsistent or the corpus requires semantic retrieval. The report
separates source limitations from observed case failures. A repair is accepted
only if it improves the suite without introducing a regression. The suite remains
fixed during optimization, so its scores measure that suite's performance rather
than held-out generalization.

The included automated tests run with controlled model responses without a
credential. Their results verify application behavior and carry no hosted-model
quality score. Keep the artifacts from actual model-backed demos in `evidence/`.
