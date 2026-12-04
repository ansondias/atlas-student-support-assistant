"""Tool schemas exposed to the LLM + a logged, guarded dispatcher over tools_stub.py.

The examiner swaps in their own tools_stub.py; we only import its public functions by name.
"""
import json
import re

import tools_stub


def _policy_number(retriever, file, pattern, default):
    """Read a threshold/window from the policy text itself, so policy numbers are not hard-coded."""
    m = re.search(pattern, retriever.docs.get(file, ""), re.I)
    return float(m.group(1)) if m else default


def annotate(name, result, retriever):
    """Attach policy interpretations to raw tool output (deterministic reasoning the LLM can quote).
    Thresholds come from attendance_policy.txt / revaluation_policy.txt / supplementary_exams.txt."""
    if not isinstance(result, dict) or not result.get("found"):
        return result
    if name == "check_attendance":
        mn = _policy_number(retriever, "attendance_policy.txt", r"Minimum attendance is (\d+(?:\.\d+)?)%", 75)
        lo = _policy_number(retriever, "attendance_policy.txt", r"Below (\d+(?:\.\d+)?)%", 65)
        fee = _policy_number(retriever, "attendance_policy.txt", r"Fee Rs\s?(\d+) per course", None)
        days = _policy_number(retriever, "attendance_policy.txt", r"apply within (\d+) working days", None)
        how = ""
        if fee is not None and days is not None:
            how = (f" (condonation needs a valid reason, fee Rs {fee:g} per course, apply within {days:g} working days "
                   f"of the shortage list)")
        bands = {}
        for course, pct in result.get("course_attendance_percent", {}).items():
            if pct >= mn:
                bands[course] = f"{pct}% >= {mn:g}%: meets the attendance requirement"
            elif pct >= lo:
                bands[course] = f"{pct}% is between {lo:g}% and {mn:g}%: eligible only if condonation is approved{how}"
            else:
                bands[course] = f"{pct}% < {lo:g}%: detained in this course (no condonation)"
        result = {**result, "policy_annotation (attendance_policy.txt, per course)": bands}
    elif name == "check_result_status" and result.get("status") == "Declared" and "declared_days_ago" in result:
        d = result["declared_days_ago"]
        rv = _policy_number(retriever, "revaluation_policy.txt", r"within (\d+) days of result declaration", 7)
        sp = _policy_number(retriever, "supplementary_exams.txt", r"within (\d+) days of result declaration", 5)
        failed = [c for c, g in result.get("grades", {}).items() if str(g).upper() == "F"]
        result = {**result, "policy_annotation (revaluation_policy.txt, supplementary_exams.txt)": {
            "revaluation_window": f"{rv:g} days; declared {d} days ago -> " +
                                  (f"open ({rv - d:g} days left)" if d <= rv else f"closed ({d - rv:g} days past)"),
            "supplementary_window": f"{sp:g} days; declared {d} days ago -> " +
                                    (f"open ({sp - d:g} days left)" if d <= sp else f"closed ({d - sp:g} days past)"),
            "active_backlogs (supplementary_exams.txt: courses with F count as active backlogs)":
                failed or "none - no F grades this semester",
            "gpa_note": "sgpa is this semester's GPA only. CGPA (across all semesters) is NOT available from any tool - "
                        "do not treat SGPA as CGPA; say CGPA could not be verified."}}
    return result

# Neutral JSON-schema definitions; converted per provider in llm_backends.py
TOOL_SPECS = [
    {
        "name": "search_policies",
        "description": "Search the university policy documents (attendance, hall ticket eligibility, exam hall rules, grading, "
                       "revaluation, supplementary exams, result publication, certificates, ID card, library, scholarship, "
                       "add/drop, grievance & anti-ragging, academic integrity, hostel, support hours). Returns the most "
                       "relevant policy files with their full text. Use it whenever you need a rule, fee, deadline or limit "
                       "that is not already in the context.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string", "description": "What to look up"}},
                       "required": ["query"], "additionalProperties": False},
    },
    {
        "name": "check_attendance",
        "description": "Live per-course attendance percentages of a student (portal data, updated every Monday).",
        "parameters": {"type": "object", "properties": {"student_id": {"type": "string", "description": "e.g. S2001"}},
                       "required": ["student_id"], "additionalProperties": False},
    },
    {
        "name": "check_result_status",
        "description": "Whether a student's semester result is declared, days since declaration (or since last exam), "
                       "per-course grades and SGPA.",
        "parameters": {"type": "object", "properties": {
            "student_id": {"type": "string"},
            "semester": {"type": "integer", "description": "Semester number; the current semester is 3"}},
            "required": ["student_id"], "additionalProperties": False},
    },
    {
        "name": "check_revaluation_status",
        "description": "Status of a revaluation request by its request ID (e.g. REV-3001).",
        "parameters": {"type": "object", "properties": {"request_id": {"type": "string"}},
                       "required": ["request_id"], "additionalProperties": False},
    },
    {
        "name": "check_library_dues",
        "description": "Outstanding library dues (Rs) of a student with details.",
        "parameters": {"type": "object", "properties": {"student_id": {"type": "string"}},
                       "required": ["student_id"], "additionalProperties": False},
    },
    {
        "name": "request_certificate",
        "description": "ACTION: creates a certificate request. Only call when the student explicitly asks to request/apply "
                       "for a certificate. Supported types: 'bonafide', 'transcript'.",
        "parameters": {"type": "object", "properties": {
            "student_id": {"type": "string"},
            "certificate_type": {"type": "string", "description": "bonafide or transcript"}},
            "required": ["student_id", "certificate_type"], "additionalProperties": False},
    },
    {
        "name": "raise_ticket",
        "description": "ACTION: raises a support ticket with the Academic Office. Only call when the student explicitly asks to "
                       "raise/file a ticket or complaint, or reports a problem that no policy or tool can resolve and asks "
                       "for help with it.",
        "parameters": {"type": "object", "properties": {
            "category": {"type": "string", "description": "e.g. Exam, Attendance, Result, Library, Certificate, Other"},
            "description": {"type": "string", "description": "One-sentence summary of the issue"},
            "student_id": {"type": "string"}},
            "required": ["category", "description"], "additionalProperties": False},
    },
    {
        "name": "get_ticket_status",
        "description": "Status of a support ticket by ticket ID (e.g. TKT-7001).",
        "parameters": {"type": "object", "properties": {"ticket_id": {"type": "string"}},
                       "required": ["ticket_id"], "additionalProperties": False},
    },
]

_ANNOTATION_DOCS = {"check_attendance": ["attendance_policy.txt"],
                    "check_result_status": ["revaluation_policy.txt", "supplementary_exams.txt"]}
BACKEND_TOOLS = {s["name"] for s in TOOL_SPECS} - {"search_policies"}
SIDE_EFFECT_TOOLS = {"request_certificate", "raise_ticket"}


class ToolSession:
    """Per-query tool executor. Records every call (for the `source` field and the trace),
    and de-duplicates side-effecting calls so a looping model can't create two tickets."""

    def __init__(self, retriever, allowed_ids=None):
        self.retriever = retriever
        self.allowed_ids = allowed_ids  # IDs the student actually typed; None = no restriction
        self.calls = []          # [{'name','args','result'}]
        self.docs_seen = {}      # file -> text (everything the model was shown)
        self._action_cache = {}

    def run(self, name, args):
        args = dict(args or {})
        try:
            if name == "search_policies":
                hits = self.retriever.search(str(args.get("query", "")), top_k=3)
                for h in hits:
                    self.docs_seen[h["file"]] = h["text"]
                result = {"results": [{"file": h["file"], "text": h["text"]} for h in hits]} if hits else \
                    {"results": [], "message": "No policy document matches this query."}
            elif name in BACKEND_TOOLS:
                fn = getattr(tools_stub, name)
                bad = self._unknown_id(args)
                if bad:  # guard: never query the backend with an ID the student did not give
                    return {"error": f"ID '{bad}' was not provided by the student. Do not guess IDs; "
                                     f"ask the student for it (status clarification_needed)."}
                if name == "check_result_status" and args.get("semester") is not None:
                    args["semester"] = int(args["semester"])
                if name == "raise_ticket":
                    args = {k: v for k, v in args.items() if k in ("category", "description", "student_id")}
                if name in SIDE_EFFECT_TOOLS:
                    key = (name, json.dumps(args, sort_keys=True))
                    if key in self._action_cache:
                        return self._action_cache[key]
                    result = fn(**args)
                    self._action_cache[key] = result
                else:
                    result = annotate(name, fn(**args), self.retriever)
                    for f in _ANNOTATION_DOCS.get(name, []) if isinstance(result, dict) and \
                            any(k.startswith("policy_annotation") for k in result) else []:
                        self.docs_seen[f] = self.retriever.docs.get(f, "")  # the model was shown this rule
            else:
                result = {"error": f"Unknown tool '{name}'."}
        except TypeError as e:
            result = {"error": f"Bad arguments for {name}: {e}"}
        except Exception as e:  # never let a backend failure crash the run
            result = {"error": f"{name} failed: {e}"}
        if name != "search_policies":
            self.calls.append({"name": name, "args": args, "result": result})
        return result

    def _unknown_id(self, args):
        if self.allowed_ids is None:
            return None
        for k in ("student_id", "request_id", "ticket_id"):
            v = args.get(k)
            if v is not None and str(v).strip().upper().replace(" ", "") not in self.allowed_ids:
                return str(v)
        return None

    def tools_used(self):
        seen = []
        for c in self.calls:
            if c["name"] not in seen and "error" not in c["result"]:
                seen.append(c["name"])
        return seen
