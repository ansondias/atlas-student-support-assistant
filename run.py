"""Atlas SkillTech Student Academic & Exam Support Assistant.
Run:  python run.py --queries queries.json --out results.json
queries.json is a JSON list of query strings. Output: JSON list, one object per query, same order.

LLM selection (see llm_backends.py): ANTHROPIC_API_KEY -> Claude; else OPENAI/GROQ/GEMINI/OPENROUTER key;
else local Ollama; else deterministic rule-based mode. Override with LLM_PROVIDER / LLM_MODEL.
"""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Optional local .env (KEY=value lines) for development; real environment variables always win.
_env = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
if os.path.exists(_env):
    for _line in open(_env, encoding="utf-8"):
        if "=" in _line and not _line.lstrip().startswith("#"):
            _k, _v = _line.strip().split("=", 1)
            os.environ.setdefault(_k.strip(), _v.strip().strip('"').strip("'"))

from agent import answer_query as _agent_answer
from llm_backends import make_backend

_BACKEND = None
_BACKEND_READY = False
TRACE = []


def _backend():
    global _BACKEND, _BACKEND_READY
    if not _BACKEND_READY:
        try:
            _BACKEND = make_backend()
        except Exception as e:
            print(f"[warn] LLM backend unavailable ({e}); using rule-based mode", file=sys.stderr)
            _BACKEND = None
        _BACKEND_READY = True
        desc = f"{_BACKEND.name}:{_BACKEND.model}" if _BACKEND else "rule-based (no LLM configured)"
        print(f"[info] backend = {desc}", file=sys.stderr)
    return _BACKEND


def answer_query(query: str) -> dict:
    return _agent_answer(query, _backend(), TRACE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queries", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--trace", default="trace.json", help="where to write the per-query tool/retrieval trace")
    args = ap.parse_args()
    queries = json.load(open(args.queries, encoding="utf-8"))
    results = []
    for i, q in enumerate(queries, 1):
        print(f"[{i}/{len(queries)}] {q}", file=sys.stderr)
        try:
            results.append(answer_query(q))
        except Exception as e:  # one bad query must never crash the whole run
            results.append({"query": q, "answer": "System error while answering.", "source": "none",
                            "confidence_or_reasoning": f"exception: {e}"})
    json.dump(results, open(args.out, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    if args.trace:
        json.dump(TRACE, open(args.trace, "w", encoding="utf-8"), indent=2, ensure_ascii=False, default=str)


if __name__ == "__main__":
    main()
