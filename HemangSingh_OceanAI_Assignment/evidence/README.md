# Recorded ForgeAI evidence

Both generated agents were evaluated using Groq-hosted `openai/gpt-oss-20b`.
Each suite contains 20 cases. The scores below describe those suites.

| Demo | Baseline | Repair attempt | Selected | Tools |
|---|---:|---|---:|---|
| [HR policy](hr/report.md) | 18/20 | 18/20, no improvement | 18/20 | None |
| [Ship-spares procurement](procurement/report.md) | 15/20 | Candidate written, rescoring stopped at the request budget | 15/20 | CSV lookup, calculator |

Each demo includes the requirements, generated definitions and tests,
scorecards, iteration log, report, and a live chat check. The HR chat check
cited the carryover rule. The procurement chat check cited the catalogue
record and returned USD 96 for eight units of HK-320. Its trace shows no
external tool call. CSV lookup and calculator execution are covered by the
local tool tests.

The HR run resumed scoring after replacing flawed cross-document cases
with compositions of generated questions from different source files.
Its reported request and token totals cover the recorded scoring and repair
phase. The procurement run completed unattended with a 42-request allowance.
The current factory permits up to three repair attempts. These recorded runs
used an iteration limit of one to share the available provider quota.

Several procurement refusal cases were short intent labels, and one dispatch
question omitted the supplier. Those cases reduce confidence in the aggregate
score. The artifact preserves the original verdicts. After review, the
generator gained a refusal-question format check and stricter slot handling.
The original runs ended before those changes could be scored. The follow-up
below verifies the revised generator on procurement.

## Procurement verification

The [follow-up run](verification-procurement/report.md) used
`qwen/qwen3.8-27b` for both generation and judging because the original model
had exhausted its request quota. ForgeAI generated a fresh 20-case suite with
five complete refusal questions. It scored **19/20** before and after the repair,
so it retained the baseline agent. Both the model and the suite differ from
the original procurement run.

The sole failing case had a response contract mismatch. The agent correctly
explained that the catalogue's stock snapshot could not establish exact live
availability, but returned `answer` where the test expected `refuse`.
The [CSV trace](verification-procurement/csv-check.json) records a successful
lookup for HK-320. The [calculator trace](verification-procurement/chat-check.json)
records the calculation `12 * 8` and a cited USD 96 subtotal. That calculator
check also shows that the intake was overly conservative when it flagged
subtotal calculations as a source gap.

Reproduce the follow-up from the repository root using a fresh output directory.

```powershell
$env:FORGE_MODEL = 'qwen/qwen3.8-27b'
$env:FORGE_JUDGE_MODEL = 'qwen/qwen3.8-27b'
python -m forgeai build --brief demos/procurement/brief.txt --docs demos/procurement/docs --out work/verify-procurement --iterations 2 --max-requests 125
```

## Additional intake check

An independent library brief asked how to book a sign-language interpreter.
The [intake artifact](rehearsal/requirements.json) flagged that neither source
provided this process. The brief and sources sit alongside it. This was an
intake-only check because the remaining hosted quota was insufficient for
another full factory run.
