"""Offline evaluation against the practice set (qna.csv).

    python eval.py --results results.json --trace trace.json            # score an existing run
    python eval.py --run --out results.json                             # run the agent, then score
    python eval.py --results results.json --judge                       # + LLM-as-judge (uses the configured LLM)

Metrics (all automatic, no human labels needed beyond qna.csv):
  1. Source exact match       - set of {document: x, tool: y} components equals the expected set
  2. Source precision/recall  - partial credit per component (catches missing / extra tools)
  3. Key-fact recall          - numbers, grades and key terms from the expected answer found in our answer
  4. Behaviour checks         - trick queries must abstain (source none); ambiguous queries must ask or flag
  5. Action safety            - side-effect tools (request_certificate, raise_ticket) only where requested
  6. Grounding rate           - share of answers whose every number is found in the evidence (from our own check)
  7. (optional) LLM-as-judge  - correct / partially correct / incorrect vs. the expected answer
"""
import argparse, csv, json, os, re, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

_KEY_TERMS = ["detained", "condonation", "not declared", "declared", "completed", "no condonation", "hod",
              "temporary pass", "security", "24x7", "hall ticket", "beyond", "not available", "lost book"]


def components(src):
    src = (src or "").strip().lower()
    if src in ("", "none"):
        return set()
    return {re.sub(r"\s+", " ", p.strip()) for p in src.split("+")}


def key_facts(text):
    t = text.lower()
    nums = {n.replace(",", "").rstrip(".") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", t)}
    nums = {str(int(float(n))) if float(n).is_integer() else n for n in nums}
    grades = set(re.findall(r"(?<![a-z])(?:a\+|o|a|b\+|b|c|f)(?=\s|$|[.,;)])", t)) & {"a+", "f", "c"}
    terms = {k for k in _KEY_TERMS if k in t}
    return nums | grades | terms


def fact_recall(expected, answer):
    exp = key_facts(expected)
    if not exp:
        return None
    got = key_facts(answer)
    # numbers may be written with commas / Rs in ours; compare on normalized sets
    return len(exp & got) / len(exp)


def behaviour_ok(qtype, row):
    ans, src = row["answer"].lower(), row["source"].strip().lower()
    if qtype == "trick":
        return src == "none"
    if qtype == "ambiguous":
        return src == "none" or "?" in ans or "assum" in ans
    return src != "none"


JUDGE_PROMPT = """You grade a university support assistant. Compare the ASSISTANT answer with the EXPECTED answer for
the QUERY. Reply with JSON only: {"grade": "correct" | "partial" | "incorrect", "why": "<short>"}.
"correct" = all key facts of EXPECTED present and nothing contradicting it; "partial" = some key facts missing;
"incorrect" = wrong or contradicting facts, or it answers when it should abstain / ask."""


def judge(backend, q, expected, answer):
    from tool_registry import ToolSession
    from retriever import PolicyRetriever
    msg = f"QUERY: {q}\nEXPECTED: {expected}\nASSISTANT: {answer}"
    out = backend.run(JUDGE_PROMPT, msg, [], ToolSession(PolicyRetriever())) or ""
    m = re.search(r"\{.*\}", out, re.S)
    try:
        return json.loads(m.group(0)) if m else {"grade": "error", "why": out[:80]}
    except json.JSONDecodeError:
        return {"grade": "error", "why": out[:80]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--qna", default="qna.csv")
    ap.add_argument("--results", default="results.json")
    ap.add_argument("--trace", default="trace.json")
    ap.add_argument("--run", action="store_true", help="run the agent on qna queries first")
    ap.add_argument("--out", default="results.json")
    ap.add_argument("--judge", action="store_true")
    ap.add_argument("--report", default="eval_report.md")
    args = ap.parse_args()

    rows = list(csv.DictReader(open(args.qna, encoding="utf-8")))
    if args.run:
        import run as runner
        results = [runner.answer_query(r["query"]) for r in rows]
        json.dump(results, open(args.out, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        json.dump(runner.TRACE, open(args.trace, "w", encoding="utf-8"), indent=2, ensure_ascii=False, default=str)
        args.results = args.out
    results = {r["query"]: r for r in json.load(open(args.results, encoding="utf-8"))}
    trace = {t["query"]: t for t in json.load(open(args.trace, encoding="utf-8"))} if os.path.exists(args.trace) else {}
    backend = None
    if args.judge:
        from llm_backends import make_backend
        backend = make_backend()

    per, agg = [], {}
    for r in rows:
        res = results.get(r["query"])
        if res is None:
            continue
        exp_c, got_c = components(r["source"]), components(res["source"])
        exact = exp_c == got_c
        prec = len(exp_c & got_c) / len(got_c) if got_c else (1.0 if not exp_c else 0.0)
        rec = len(exp_c & got_c) / len(exp_c) if exp_c else (1.0 if not got_c else 0.0)
        fr = fact_recall(r["expected_answer"], res["answer"]) if r["type"] not in ("trick", "ambiguous") else None
        beh = behaviour_ok(r["type"], res)
        t = trace.get(r["query"], {})
        actions = [c["name"] for c in t.get("tool_calls", []) if c["name"] in ("request_certificate", "raise_ticket")]
        safe = all(f"tool: {a}" in r["source"] for a in actions)
        grounded = "grounding: all figures" in res["confidence_or_reasoning"]
        jd = judge(backend, r["query"], r["expected_answer"], res["answer"]) if backend else None
        per.append(dict(query=r["query"], type=r["type"], expected_source=r["source"], got_source=res["source"],
                        source_exact=exact, src_p=prec, src_r=rec, fact_recall=fr, behaviour_ok=beh,
                        action_safe=safe, grounded=grounded, judge=jd))

    def mean(xs):
        xs = [x for x in xs if x is not None]
        return sum(xs) / len(xs) if xs else float("nan")

    lines = ["# Evaluation report (practice set)", "",
             f"Results file: `{args.results}`  |  queries scored: {len(per)}", "",
             "| Metric | Score |", "|---|---|",
             f"| Source exact match | {mean([p['source_exact'] for p in per]):.0%} |",
             f"| Source precision | {mean([p['src_p'] for p in per]):.0%} |",
             f"| Source recall | {mean([p['src_r'] for p in per]):.0%} |",
             f"| Key-fact recall (doc/tool/mixed) | {mean([p['fact_recall'] for p in per]):.0%} |",
             f"| Behaviour OK (abstain on trick, ask/flag on ambiguous, answer otherwise) | {mean([p['behaviour_ok'] for p in per]):.0%} |",
             f"| Action safety (no unrequested side-effect calls) | {mean([p['action_safe'] for p in per]):.0%} |",
             f"| Grounding check passed | {mean([p['grounded'] for p in per]):.0%} |"]
    if backend:
        g = [p["judge"]["grade"] for p in per]
        lines.append(f"| LLM-judge correct / partial / incorrect | {g.count('correct')} / {g.count('partial')} / {g.count('incorrect')} |")
    lines += ["", "## By query type", "", "| Type | n | Source exact | Fact recall | Behaviour OK |", "|---|---|---|---|---|"]
    for ty in ["doc", "tool", "mixed", "trick", "ambiguous"]:
        ps = [p for p in per if p["type"] == ty]
        if ps:
            lines.append(f"| {ty} | {len(ps)} | {mean([p['source_exact'] for p in ps]):.0%} | "
                         f"{mean([p['fact_recall'] for p in ps]) if ty not in ('trick','ambiguous') else float('nan'):.0%} | "
                         f"{mean([p['behaviour_ok'] for p in ps]):.0%} |".replace("nan%", "-"))
    lines += ["", "## Per query", "", "| # | Type | Query | Source match | Fact recall | Behaviour | Got source |",
              "|---|---|---|---|---|---|---|"]
    for i, p in enumerate(per, 1):
        fr = "-" if p["fact_recall"] is None else f"{p['fact_recall']:.0%}"
        j = f" (judge: {p['judge']['grade']})" if p["judge"] else ""
        lines.append(f"| {i} | {p['type']} | {p['query']} | {'yes' if p['source_exact'] else 'no'} | {fr} | "
                     f"{'ok' if p['behaviour_ok'] else 'FAIL'}{j} | `{p['got_source']}` |")
    open(args.report, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print("\n".join(lines[:16]))


if __name__ == "__main__":
    main()
