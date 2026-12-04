# Smart Student Academic & Exam Support Assistant: Write-up

**Anson Dias · APP ID 2307040 · LLM & Agentic AI Practical**  ·  LLM: Gemini (`gemini-3.5-flash-lite`, free tier: 500 requests/day) through an OpenAI-compatible API. Claude, OpenAI, Groq and local Ollama also work.

## 1. Architecture and why
**A hybrid of RAG and a tool-calling agent, with guards enforced in code.** The query set mixes three needs:
- static policy (needs retrieval)
- live per-student values or actions (needs tools)
- both at once, where the tool value decides which rule applies (68% attendance → condonation; result declared 10 days ago → the 7-day revaluation window has closed)

Pure RAG can't read live data. Fine-tuning would memorise data that changes and can't cite sources. So the LLM plans the tool calls, and code does what must never go wrong.

Pipeline per query:
1. **Regex entity extraction:** S2001, REV-3002, TKT-7001, semester.
2. **BM25 retrieval** over the 16 docs (one doc = one chunk), with a synonym map for student phrasing. The top 3 docs go into the prompt; a `search_policies` tool fetches more.
3. **Intent router:** the model is shown only the tools the query needs. Action tools (`request_certificate`, `raise_ticket`) are offered only on an explicit request.
4. **LLM tool loop** (temperature 0, at most 8 steps). Tool outputs carry **policy annotations** computed from thresholds parsed out of the docs (e.g. "68% is between 65% and 75%: condonation needed"), so the model never does the threshold arithmetic itself.
5. **Structured final JSON:** `status` (answered / clarification_needed / not_available), answer, documents used, reasoning.
6. **Code-side checks** before output (§2). If the LLM is unavailable, a deterministic **rule-based mode** answers instead, so the run never crashes.

## 2. Hallucination control
- **The `source` field is computed, not generated.** It lists tools that actually ran plus documents the model cited *and* was shown. The model cannot invent a source.
- **Numeric grounding check:** every number in the answer must appear in the query, the docs or the tool outputs. If not, a no-tools fact-checker pass rewrites the answer from the evidence, and any sentence still unsupported is removed.
- **Abstention:** only document and tool facts are allowed. Anything else gets `not_available` and `source: none`.
- **ID guard:** the backend is never called with an ID the student didn't type, so no guessed IDs appear in the examiner's call log.
- **Action safety:** actions are de-duplicated. An answer claiming an action that never ran is replaced with an honest failure message. A requested action that the model skipped gets one retry.

## 3. Ambiguity
If a personal value is needed and the ID is missing, or the query is too vague, the system returns `clarification_needed` with `source: none`. The answer asks one short question and may add the general rule, labelled as general. Small defaults (e.g. "current semester 3") are stated explicitly, never silently assumed.

## 4. Evaluation
Methods: (1) source exact match + component precision/recall, (2) key-fact recall vs. expected answers, (3) behaviour tests (abstain on trick, ask on ambiguous), (4) action safety from the call trace, (5) groundedness rate, (6) LLM-as-judge. Not run: (7) retrieval hit@k, human rating, latency/cost, paraphrase robustness, red-teaming. Methods 1–6 are implemented in `eval.py` and were run on the 20 practice queries (`eval_report.md`). A further 12 unseen dev queries (`dev_queries.json`) test generalisation.

| Metric (20 practice queries) | Rule-based baseline | qwen2.5:7b, first run | **Gemini 3.5 Flash-Lite, final** |
|---|---|---|---|
| Source exact match | 55% | 50% | **95%** |
| Key-fact recall | 92%† | 74% | **89%** |
| Behaviour: abstain on trick / ask on ambiguous | 90% | 85% | **100%** |
| Action safety / grounding passed | 100% / 90% | 85% / 95% | **100% / 100%** |

†Inflated: the baseline pastes whole policy files. **Evaluation drove the design:** qwen's unrequested tickets → intent router and action guard; invented numbers → grounding repair; Flash's 20/day quota → Flash-Lite and backoff; over-citation (55%) → citation rule (95%); SGPA reported as CGPA (dev set) → explicit tool annotations.

## 5. Known limitations
- The synonym table is hand-built, so very unusual phrasing can miss a document. `search_policies` partly mitigates this.
- Pending university fees can't be checked with any tool, so hall-ticket answers mark that condition as *not verified*.
- The grounding check covers numbers, not every claim.
- Free-tier limits (15 requests/minute, 500/day) make a 12-query run take 2–4 minutes. The client waits as long as the provider asks. CGPA isn't available from any tool, so scholarship answers flag it as unverified.
- The docs don't say whether time windows are working days or calendar days. Tool "days ago" values are compared directly.
