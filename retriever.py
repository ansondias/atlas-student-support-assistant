"""Lightweight BM25 retriever over the policy documents in docs/.

The corpus is 16 short files, so each file is one retrieval unit (chunk = document).
No embedding model or vector DB is needed: BM25 is deterministic, dependency-free and
explainable in the viva. A small synonym table bridges student phrasing ("bunk classes",
"rechecking") to policy vocabulary ("attendance", "revaluation").
"""
import math
import os
import re
from collections import Counter

DOCS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs")

_STOP = set("""a an the is are was were be been am i me my we our you your he she it its they them
of to in on at by for with from as and or not no do does did can could should would will shall may
might must have has had this that these those what which who whom how when where why if then than so
there here about into over under up down out any some all per please tell know want need get got""".split())

# student phrasing -> policy vocabulary (query expansion)
_SYNONYMS = {
    "miss": ["attendance", "absent"], "bunk": ["attendance"], "absent": ["attendance"], "classes": ["attendance"],
    "shortage": ["attendance", "condonation"], "detained": ["attendance", "detention"], "detain": ["attendance", "detention"],
    "recheck": ["revaluation"], "rechecking": ["revaluation"], "reevaluation": ["revaluation"], "re-evaluation": ["revaluation"],
    "fail": ["supplementary", "grade", "backlog"], "failed": ["supplementary", "grade", "backlog"], "backlog": ["supplementary"],
    "retest": ["supplementary"], "reexam": ["supplementary"], "kt": ["supplementary", "backlog"],
    "marks": ["grading", "grade"], "cgpa": ["grading", "scholarship"], "sgpa": ["grading"], "pass": ["grading"],
    "admit": ["hall", "ticket"], "eligible": ["eligibility", "hall", "ticket"], "eligibility": ["hall", "ticket"],
    "appear": ["eligibility", "hall", "ticket"], "phone": ["mobile", "exam", "hall"], "late": ["late", "entry"],
    "elective": ["add", "drop", "courses"], "change": ["add", "drop"], "switch": ["add", "drop"],
    "ragging": ["anti-ragging", "helpline"], "complaint": ["grievance"], "harass": ["ragging", "grievance"],
    "copy": ["malpractice", "plagiarism"], "cheating": ["malpractice"], "cheat": ["malpractice"],
    "book": ["library"], "books": ["library"], "fine": ["fine", "library"], "dues": ["library", "dues"], "owe": ["dues", "library"],
    "id": ["id", "card"], "lost": ["lost", "replacement"], "certificate": ["certificates"], "bonafide": ["certificates"],
    "transcript": ["certificates"], "degree": ["certificates"], "hostel": ["hostel", "curfew"], "curfew": ["hostel"],
    "outpass": ["hostel"], "scholarship": ["scholarship", "renewal"], "office": ["support", "hours"],
    "timing": ["hours"], "timings": ["hours"], "open": ["hours"], "result": ["result", "publication"],
    "results": ["result", "publication"], "declared": ["result", "declaration"],
}


def _tokens(text):
    toks = re.findall(r"[a-z0-9]+(?:[-'][a-z0-9]+)*", text.lower())
    out = []
    for t in toks:
        if t in _STOP:
            continue
        if len(t) > 4 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]  # crude plural folding
        out.append(t)
    return out


class PolicyRetriever:
    def __init__(self, docs_dir=DOCS_DIR, k1=1.4, b=0.6, title_boost=2):
        self.docs = {}
        for fn in sorted(os.listdir(docs_dir)):
            if fn.endswith(".txt"):
                with open(os.path.join(docs_dir, fn), encoding="utf-8") as f:
                    self.docs[fn] = f.read().strip()
        self.k1, self.b = k1, b
        self.doc_toks = {}
        for fn, text in self.docs.items():
            title = text.splitlines()[0] + " " + fn.replace("_", " ").replace(".txt", "")
            self.doc_toks[fn] = _tokens(text) + _tokens(title) * title_boost
        self.N = len(self.docs)
        self.avgdl = sum(len(t) for t in self.doc_toks.values()) / max(self.N, 1)
        df = Counter()
        for toks in self.doc_toks.values():
            df.update(set(toks))
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}
        self.tf = {fn: Counter(toks) for fn, toks in self.doc_toks.items()}

    def _expand(self, query):
        q = _tokens(query)
        extra = []
        for t in q:
            extra += [s.rstrip("s") if len(s) > 4 and s.endswith("s") else s for s in _SYNONYMS.get(t, [])]
        return q + extra

    def score(self, query):
        q = self._expand(query)
        scores = {}
        for fn, tf in self.tf.items():
            dl = len(self.doc_toks[fn])
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            scores[fn] = s
        return sorted(scores.items(), key=lambda x: -x[1])

    def search(self, query, top_k=3, min_score=1.0):
        """Return [{'file','score','text'}] for the top_k docs above min_score."""
        return [{"file": fn, "score": round(s, 2), "text": self.docs[fn]}
                for fn, s in self.score(query)[:top_k] if s >= min_score]
