"""Deterministic fallback used when no LLM is configured or the LLM call fails.

It is deliberately conservative: it returns the matching policy text verbatim, or the raw tool
result, and otherwise abstains. It never composes new facts. It doubles as the evaluation
baseline ("how much does the LLM add over keyword routing?").
"""
import re

_PERSONAL = re.compile(r"\b(my|mine|me|i|i am|i.m|am i|can i)\b", re.I)
_TOOL_RULES = [  # (keyword pattern, tool name)
    (re.compile(r"attendance|classes|condonation|detain|hall ticket|appear", re.I), "check_attendance"),
    (re.compile(r"result|grade|sgpa|declared|revaluation|supplementary", re.I), "check_result_status"),
    (re.compile(r"library|dues|fine|book|hall ticket", re.I), "check_library_dues"),
]


def _fmt(name, r):
    if not r.get("found", r.get("success", True)):
        return r.get("message", "Not found.")
    if name == "check_attendance":
        return "Attendance: " + ", ".join(f"{c} {p}%" for c, p in r["course_attendance_percent"].items()) + \
               f" (overall {r['overall_percent']}%)."
    if name == "check_result_status":
        if r.get("status") == "Declared":
            return (f"Semester {r['semester']} result declared {r['declared_days_ago']} days ago; grades: " +
                    ", ".join(f"{c} {g}" for c, g in r["grades"].items()) + f"; SGPA {r['sgpa']}.")
        return f"Semester {r['semester']} result not declared yet (last exam {r.get('last_exam_days_ago')} days ago)."
    if name == "check_library_dues":
        return f"Library dues: Rs {r['dues_inr']}. {r['details']}"
    if name == "check_revaluation_status":
        return "Revaluation " + ", ".join(f"{k}: {v}" for k, v in r.items() if k not in ("found",)) + "."
    if name == "get_ticket_status":
        return "Ticket " + ", ".join(f"{k}: {v}" for k, v in r.items() if k not in ("found",)) + "."
    if name == "request_certificate":
        return (f"Request {r['request_id']} created for a {r['certificate_type']} certificate: fee Rs {r['fee_inr']}, "
                f"ready in {r['working_days']} working days after payment. {r['status']}.")
    return str(r)


def rule_based_answer(query, rq, ent, retriever, session):
    parts, docs = [], []
    sid = (ent.get("student_ids") or [None])[0]
    for rid in ent.get("revaluation_ids", []):
        parts.append(_fmt("check_revaluation_status", session.run("check_revaluation_status", {"request_id": rid})))
    for tid in ent.get("ticket_ids", []):
        parts.append(_fmt("get_ticket_status", session.run("get_ticket_status", {"ticket_id": tid})))
    cert = re.search(r"\b(bonafide|transcript)\b", query, re.I)
    info_only = re.search(r"\bhow (do|does|can|to|long|much)\b|\b(fee|cost|process|procedure)\b", query, re.I)
    if sid and cert and not info_only and re.search(r"\b(request|apply|issue|need|want|get)\b", query, re.I):
        r = session.run("request_certificate", {"student_id": sid, "certificate_type": cert.group(1).lower()})
        parts.append(_fmt("request_certificate", r))
    elif sid:
        for pat, tool in _TOOL_RULES:
            if pat.search(query) and tool not in [c["name"] for c in session.calls]:
                args = {"student_id": sid}
                if tool == "check_result_status" and ent.get("semester"):
                    args["semester"] = ent["semester"]
                parts.append(_fmt(tool, session.run(tool, args)))
    hits = retriever.search(rq, top_k=1, min_score=4.0)
    if hits:
        session.docs_seen[hits[0]["file"]] = hits[0]["text"]
        body = " ".join(hits[0]["text"].splitlines()[1:])
        parts.append(f"Policy ({hits[0]['file']}): {body}")
        docs.append(hits[0]["file"])
    if not info_only and re.search(r"\b(raise|file|open|create)\b.{0,20}\b(ticket|complaint)\b", query, re.I):
        r = session.run("raise_ticket", {"category": "Other", "description": query[:200], **({"student_id": sid} if sid else {})})
        parts.insert(0, f"Ticket {r['ticket_id']} raised ({r['status']}, assigned to {r['assigned_to']}, "
                        f"expected response {r['expected_response']}).")
    if not sid and _PERSONAL.search(query) and not session.calls and re.search(
            r"attendance|result|dues|owe|ticket|eligib|appear|miss|library", query, re.I):
        return {"status": "clarification_needed",
                "answer": "Please share your student ID (the S-number on your ID card) so I can check your record. " + " ".join(parts),
                "documents_used": docs, "reasoning": "rule-based fallback: personal query without a student ID"}
    if not parts:
        return {"status": "not_available", "answer": "I don't have that information in the university policies or "
                "student records. Please contact the Academic Office.", "documents_used": [],
                "reasoning": "rule-based fallback: no tool keyword or policy document matched"}
    return {"status": "answered", "answer": " ".join(parts), "documents_used": docs,
            "reasoning": "rule-based fallback: keyword routing to tools + top BM25 policy document (verbatim)"}
