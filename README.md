# Atlas SkillTech – Student Academic & Exam Support Assistant

**Course:** LLM & Agentic AI – Practical Exam  |  **Student:** Anson Dias (APP ID 2307040)

## Run

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...           # or ANTHROPIC_API_KEY / OPENAI_API_KEY / GROQ_API_KEY
                                   # (a local .env file with KEY=value also works; never submit it)
python run.py --queries queries.json --out results.json
python eval.py --results results.json --trace trace.json      # evaluation on the practice set
```

The provider is picked automatically from whichever key is set. You can override it with `LLM_PROVIDER` (`anthropic|openai|groq|gemini|openrouter|ollama|rules`) and `LLM_MODEL`. The default models are `claude-opus-5-5` (effort `medium`, set with `LLM_EFFORT`), `gpt-4.1-mini`, `llama-3.3-70b-versatile`, `gemini-3.5-flash-lite`, and `qwen2.5:7b` for Ollama. If no key is set and no Ollama server is running, the system still answers in **rule-based mode**. `run.py` also writes `trace.json`, which records every retrieval and tool call per query.

### Optional: chat page for demos

```bash
python app.py        # then open http://127.0.0.1:8000
```

`app.py` is a local web app (Python standard library only, no extra packages). It is **not** part of the graded run, and `run.py` does not depend on it. It calls the same `answer_query()` as `run.py`, so it shows exactly what the graded run produces.
* **Chat:** example questions for each query type (policy, live record, record + policy, trick, ambiguous, action), plus sample IDs. Each answer card shows its status, response time and source chips.
* **Inspector:** shows step by step how the selected answer was built:
  1. IDs found
  2. BM25 retrieval scores
  3. which tools the router offered and which it hid
  4. each tool call and its raw result
  5. the safety checks (grounding, confidence, mode)
  6. the final JSON
* **Extras:**
  * copy an answer's JSON
  * export the session as `results.json` (graded format)
  * ask again, or retry after an error
  * light/dark/auto theme
  * keyboard shortcuts
  * the conversation survives a page refresh
  * mobile layout

| File | Role |
|---|---|
| `run.py` | CLI and output format, unchanged from the starter |
| `agent.py` | Pipeline, system prompt, source attribution, grounding check and repair |
| `retriever.py` | BM25 retriever over `docs/` with a student-phrasing synonym table |
| `tool_registry.py` | Tool schemas, logged dispatcher, ID guard, action de-duplication, policy annotations |
| `llm_backends.py` | Tool-calling loop for Claude (`anthropic` SDK) and OpenAI-compatible APIs |
| `rules_fallback.py` | Deterministic no-LLM mode, also used as the evaluation baseline |
| `eval.py` | Automatic metrics and an optional LLM-as-judge |
| `app.py` | Optional local chat page with a pipeline inspector, for demos (not used by the graded run) |
| `results.json`, `trace.json`, `eval_report.md` | Final Gemini run on the 20 practice queries: output, per-query tool/retrieval trace, scores |
| `outputs/` | Dev-set run (12 new queries), rule-based baseline, first qwen2.5:7b run |
| `WRITEUP.pdf` / `WRITEUP.md` | One-page write-up |

## Architecture and why

```
query ─► regex entity extraction (S2001, REV-3002, TKT-7001, semester)
      ─► BM25 retrieval: top-3 policy files go into the prompt
      ─► intent router: offers only the tools the query needs; action tools only on an explicit request
      ─► LLM agent loop (tool calling, ≤8 steps)
           tools: search_policies + the routed subset of the 7 backend tools in tools_stub.py
           guard: backend called only with IDs the student typed; side-effect tools de-duplicated
           tool outputs annotated with policy thresholds read from docs (e.g. 68% → "condonation needed")
      ─► final JSON {status, answer, documents_used, reasoning}
      ─► code-side checks: source built from executed tools + cited docs actually shown to the model;
         numeric grounding check → one repair pass, then strip sentences with unsupported numbers;
         answers that claim an action that never ran are blocked; requested actions get one retry
      ─► {query, answer, source, confidence_or_reasoning}
```

* **Hybrid RAG + tool-calling agent.** Policy questions need retrieval and personal questions need live tools. The mixed questions need both, and the tool value decides which rule applies (68% → condonation, declared 10 days ago → revaluation closed). An agent loop lets the model chain these steps. Pure RAG can't read live data. A fine-tuned model would memorise data that changes, and it can't show its sources.
* **BM25 instead of embeddings.** There are only 16 short files, so each file is one chunk. BM25 is deterministic, needs no extra model, and is easy to explain. A synonym map handles student phrasing ("miss classes" → attendance, "rechecking" → revaluation). IDs are removed from the retrieval query, so "ID S2003" does not pull in the ID-card policy.
* **Resilience across providers and quotas.** Gemini free-tier quotas are per model per day: Flash models allow only 20 requests a day (our first Gemini run exhausted `gemini-flash-latest` after 4 queries), while Flash-Lite models allow 500 a day and 15 a minute. So the default is `gemini-3.5-flash-lite`. When a model's daily quota runs out, or a model is retired (HTTP 404), the backend switches to the next model in a fallback chain (other Flash-Lite models first, then Flash; override with `LLM_FALLBACK_MODELS`). Per-minute limits are retried after the delay the provider asks for. If no LLM is reachable at all, the rule-based mode still answers.
* **The router and checks are in code, not in the prompt.** Our first full run on a 7B model showed the agent raising tickets nobody asked for, claiming a certificate was requested without calling the tool, and calling unrelated tools. A prompt can only *ask* the model to behave, while code enforces it for any model. That is why tool gating, action checks and source attribution live in code.
* **Deterministic work lives in code; the LLM writes the language.** Threshold comparisons (per-course attendance bands, revaluation and supplementary windows) are attached to tool outputs as `policy_annotation`. The numbers are parsed from the policy text, not hard-coded. This removes the arithmetic mistakes small models make.

## Hallucination control

1. **The source field is computed, not generated.** `source` lists only tools that actually ran without error, plus documents the model cited *and* was actually shown. The model cannot invent a source.
2. **Grounding check.** Every number in the answer must appear in the query, the retrieved documents or the tool outputs. If one doesn't, a fact-checker pass with no tools rewrites the answer from the evidence. The result is reported in `confidence_or_reasoning` (`grounding: …`, `confidence: high/medium/low`).
3. **Abstention.** The prompt allows only facts from documents and tools. If neither has the answer, the status is `not_available`, the source is `none`, and the answer says the information isn't available.
4. **ID guard.** The backend is never called with an ID the student didn't type. A guessed ID gets an error asking the model to request it instead, so no hallucinated calls show up in the examiner's log.
5. **Action safety.** The intent router only offers `request_certificate` and `raise_ticket` when the student explicitly asks for that action. "How do I get a bonafide?" does not count; that is a question about the process. Each action runs at most once per query. If the answer claims an action that didn't run (for example, it names a CERT-/TKT- id no tool returned), the answer is replaced with an honest failure message.
6. **Tool gating.** Read-only tools are routed by intent too, so the examiner's call log contains no "just in case" calls. If the intent is unknown but an ID is present, all read-only tools are offered.

## Ambiguity

If a personal value is needed but no ID is given, or the question is too vague (which course? which semester?), the agent returns `status = clarification_needed` and `source = none`. It asks a short question and may add the general rule, labelled as general information. Small, reasonable defaults are allowed but always stated: for example, "assuming the current semester 3" when the student doesn't name one.

## Evaluation

Ways to evaluate:
1. **Source attribution:** exact match, plus precision and recall over the source components.
2. **Answer correctness:** key-fact recall, i.e. the numbers, grades and key terms from the expected answer that appear in ours.
3. **Behaviour tests:** abstain on trick queries, ask or flag on ambiguous ones.
4. **Action safety:** no unrequested side-effect calls, checked from the trace.
5. **Groundedness rate:** answers whose figures are all found in the evidence.
6. **LLM-as-judge** (`--judge`): correct / partial / incorrect against the expected answer.
7. Others not implemented: retrieval hit@k, human rating, latency and cost per query, adversarial red-team queries, and robustness to paraphrase.

**Implemented:** methods 1–6 in `eval.py` on `qna.csv` (20 practice queries), comparing the rule-based baseline with the LLM agent. A second set of new queries in `dev_queries.json` tests generalisation.

### Results on the 20 practice queries (`eval_report.md`, baseline and qwen reports in `outputs/`)

| Metric | Rule-based baseline | qwen2.5:7b, first run (before code guards) | **Gemini 3.5 Flash-Lite (final)** |
|---|---|---|---|
| Source exact match | 55% | 50% | **95%** |
| Source precision / recall | 70% / 79% | 60% / 80% | **98% / 98%** |
| Key-fact recall | 92%* | 74% | **89%** |
| Behaviour OK (abstain on trick, ask on ambiguous, answer otherwise) | 90% | 85% | **100%** |
| Action safety (no unrequested side effects) | 100% | 85% | **100%** |
| Grounding check passed | 90% | 95% | **100%** |
| Queries that fell back to rule-based mode | n/a | 0 | **0** |

\*The baseline pastes whole policy files, which inflates key-fact recall. Its answers are not usable as replies.

By type (Gemini): doc 10/10, tool 5/5, trick 1/1, ambiguous 1/1 exact source match; mixed 2/3. The one miss (#17) cites the hall-ticket rule instead of the attendance rule; the answer itself is correct. The 12 new dev queries (`dev_queries.json`, written by me) were also run; see `outputs/dev_results.json`.

**What the evaluation changed (each fix is general, not specific to a practice query):**
1. **The first qwen run raised 3 tickets nobody asked for and claimed a certificate request that never ran.** That led to the intent router, the action guard and the action-claim check, bringing action safety to 100%.
2. **The grounding check caught invented numbers** ("24 classes"). That led to the repair pass and sentence stripping.
3. **The first Gemini run exhausted the 20-requests/day Flash quota after 4 queries.** That led to the switch to Flash-Lite (500/day), rate-limit backoff, and the model fallback chain.
4. **Over-citation** (extra related policy files) kept source exact match at 55%. Citation rule 8 (cite only the deciding document; none for pure tool look-ups) raised it to 95%.
5. **The ambiguous query was sometimes answered instead of asked.** A deterministic check now catches own-situation questions with no student ID.
6. **Dev queries exposed two scholarship errors:** the model called SGPA "CGPA", and it missed an F grade as an active backlog. The tool annotations now state both explicitly.

## Known limitations

* The retrieval synonym table is hand-written, so very unusual phrasing may miss the right document. The `search_policies` tool partly covers this.
* Pending university fees can't be checked with any tool, so hall-ticket answers say that condition is unverified.
* The grounding check covers numbers, not every claim. A wrong statement with no numbers in it isn't caught automatically.
* Quality depends on the model. The 7B local model (used for offline development) sometimes calls unneeded read-only tools or chooses the wrong status. Larger API models follow the instructions better.
* CGPA is not available from any tool (only semester SGPA), so scholarship answers mark CGPA as unverified.
* Free-tier Gemini: 15 requests/minute and 500/day for Flash-Lite. A 12-query run uses about 40 requests and takes 2–4 minutes.
* `days ago` values from the tools are compared directly with the policy windows. The documents don't say whether those windows are calendar days or working days.
