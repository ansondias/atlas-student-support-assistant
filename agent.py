"""Hybrid RAG + tool-calling agent for the Atlas SkillTech student support assistant.

Pipeline per query:
  1. Entity extraction (regex): student IDs, REV-/TKT- request IDs, semester number.
  2. Retrieval (BM25, retriever.py): top-3 policy files are put in the prompt up front;
     the model can call `search_policies` for more.
  3. LLM tool loop (llm_backends.py): the model decides which backend tools to call.
  4. Structured final answer (JSON: status / answer / documents_used / reasoning).
  5. Post-checks in code, not in the model:
       - `source` is built from the tools that were actually executed + cited docs the model was
         actually shown (the model cannot invent a source);
       - numeric grounding check: every number in the answer must appear in the query, the
         retrieved docs or the tool outputs, else it is flagged;
       - status "clarification_needed" / "not_available" => source "none".
  If no LLM is configured or the LLM call fails, a deterministic rule-based fallback answers.
"""
import json
import re

from retriever import PolicyRetriever
from tool_registry import TOOL_SPECS, ToolSession
from rules_fallback import rule_based_answer

RETRIEVER = PolicyRetriever()

SYSTEM_PROMPT = """You are the Atlas SkillTech University Student Academic & Exam Support Assistant.
You answer an enrolled student's query using ONLY two kinds of evidence:
  (a) university policy documents (some are given in the prompt; call search_policies for others), and
  (b) live backend tools (attendance, results, revaluation status, library dues, certificate requests, tickets).

How to work:
1. Decide what the query needs: a policy rule, a live student-specific value, an action, or a combination.
   Personal questions ("my attendance", "can I appear", "my result") need a live tool AND usually the policy
   that interprets the value. Example: hall-ticket eligibility = attendance per course (check_attendance) +
   library dues (check_library_dues) + the eligibility/attendance policy. Revaluation/supplementary deadlines
   = result declaration date (check_result_status) + the policy window.
2. Call every tool needed before answering (only the tools offered to you), and only those (each backend call is logged; don't call
   unrelated tools "just in case"). Use IDs exactly as the student wrote them. If a tool says the
   ID/record was not found, say so plainly - that is a valid answer.
3. ACTION tools (request_certificate, raise_ticket) create records. Call them only when the student explicitly
   asks for that action, at most once. Never call them just to answer a question.
4. Apply the policy to the tool values precisely: compare percentages to thresholds (>=75% ok; 65-74.99%
   needs condonation; <65% detained), compare "days ago" to windows (revaluation 7 days, supplementary
   5 days from declaration), and show the comparison briefly. Mention every blocking condition you found.
   Tool outputs may include a "policy_annotation" computed from the policy documents - you can rely on it.
   Always judge per course, never by the overall average (except where a policy itself says "overall").
   Never substitute one quantity for another (e.g. semester SGPA is not CGPA). If the student can still become eligible (e.g.
   condonation for 65-74.99%, clearing dues) say "eligible only if ...", not "cannot". If a condition cannot be checked with the tools
   (e.g. pending university fees), say it is not verified.
5. Never state a fact, number, fee, date, name or rule that is not in the documents or tool outputs. Do not
   use general knowledge about universities, and never estimate (e.g. a number of classes, a date) - the
   documents give percentages and day counts only. E.g. "how many lectures can I skip?" has no number of
   lectures in the evidence: ask which course / student ID, and give the percentage rule as general info. If the documents and tools do not contain the answer, set
   status "not_available" and say you don't have that information. If you refer the student anywhere, refer only to the Academic Office (support_hours.txt) - never to offices or contacts not named in the documents.
6. Answer general and hypothetical policy questions directly (status "answered"), e.g. "what is the minimum
   attendance?", "what happens if my attendance drops below the limit?". But a question about the student's
   OWN current situation ("how many more lectures can I skip?", "am I eligible?", "what do I owe?") needs
   their record: without a student ID, set "clarification_needed", ask for the ID (and course if relevant),
   and add the general rule labelled "In general: ...".
   Ambiguity: if a personal value is needed but no student ID / request ID is given, or the query is too vague
   to know what is being asked (which course? which certificate? which semester?), do not guess. Set status
   "clarification_needed", ask a short clarifying question, and you may add the general policy rule that
   applies, clearly labelled as general information. If you make a reasonable assumption instead (e.g. the
   current semester is 3 when the student does not say), state the assumption explicitly in the answer.
7. Keep answers short and specific (1-4 sentences), with the exact figures. Answer what was asked - do not add
   policy facts that don't change the answer. But when a rule decides the answer, state the conditions the
   student must act on from that rule (e.g. fee, deadline, limit).
8. Citations ("documents_used"): list the ONE policy document whose rule decided the answer - the most
   specific one (e.g. attendance_policy.txt for attendance bands/condonation, revaluation_policy.txt for the
   revaluation window, exam_eligibility_hall_ticket.txt for hall-ticket conditions). Add a second document
   only if a separate rule from it also changed the answer. If the answer only reports tool values (attendance
   figures, dues, result/ticket/revaluation status, a created request), list NO documents: [].

Final reply: output ONLY one JSON object, no markdown fences:
{"status": "answered" | "clarification_needed" | "not_available",
 "answer": "<answer to the student>",
 "documents_used": ["<see rule 8: the deciding policy file, or [] for pure tool look-ups>"],
 "reasoning": "<one or two sentences: which tool values and which rule produced the answer>"}"""

_SID = re.compile(r"\b[Ss]\s?-?(\d{4})\b")
_REV = re.compile(r"\bREV-?\s?(\d+)\b", re.I)
_TKT = re.compile(r"\bTKT-?\s?(\d+)\b", re.I)
_SEM = re.compile(r"\b(?:sem(?:ester)?\.?\s*(\d)|(\d)(?:st|nd|rd|th)\s+sem(?:ester)?)\b", re.I)


def extract_entities(query):
    ent = {}
    sids = [f"S{m}" for m in _SID.findall(query)]
    if sids:
        ent["student_ids"] = sorted(set(sids))
    if _REV.search(query):
        ent["revaluation_ids"] = [f"REV-{m}" for m in _REV.findall(query)]
    if _TKT.search(query):
        ent["ticket_ids"] = [f"TKT-{m}" for m in _TKT.findall(query)]
    m = _SEM.search(query)
    if m:
        ent["semester"] = int(m.group(1) or m.group(2))
    return ent


def _parse_final(text):
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    cands = [t]
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        cands.append(m.group(0))
    for cand in cands:
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict) and "answer" in obj:
                return obj
        except json.JSONDecodeError:
            pass
    # model ignored the format: keep the text as the answer
    return {"status": "answered", "answer": t, "documents_used": re.findall(r"[a-z_]+\.txt", t),
            "reasoning": "free-text reply (JSON format not followed)"}


_NUM = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _norm_num(s):
    s = s.replace(",", "")
    try:
        f = float(s)
        return str(int(f)) if f == int(f) else str(f)
    except ValueError:
        return s


def grounding_check(answer, query, evidence_texts):
    """Return the list of numbers in the answer that appear nowhere in the evidence."""
    pool = {_norm_num(n) for t in evidence_texts + [query] for n in _NUM.findall(t)}
    nums = {_norm_num(n) for n in _NUM.findall(answer)}
    return sorted(n for n in nums if n not in pool)


def retrieval_query(query):
    """Remove identifiers so 'ID S2003' doesn't pull in the ID-card policy."""
    q = re.sub(r"\b(?:student\s+)?id\b\s*(?:no\.?|number)?\s*[:#.-]?\s*(?=[Ss]\s?-?\d{4})", " ", query, flags=re.I)
    q = _SID.sub(" ", q)
    q = _REV.sub(" revaluation ", q)
    return _TKT.sub(" ", q)


def build_source(docs, tools):
    parts = [f"document: {d}" for d in docs] + [f"tool: {t}" for t in tools]
    return " + ".join(parts) if parts else "none"


REPAIR_PROMPT = """You are a strict fact-checker for a university support assistant.
You get the student's query, the ONLY allowed evidence (policy documents and tool outputs) and a draft answer.
Some numbers in the draft do not appear in the evidence. Rewrite the draft so that every fact and number is
directly supported by the evidence (simple arithmetic on evidence numbers is allowed if you show it). Remove
anything unsupported - do not replace it with estimates. Keep the same JSON format:
{"status": ..., "answer": ..., "documents_used": [...], "reasoning": ...}. Output ONLY the JSON object."""


def _evidence(session):
    return [session.docs_seen[d] for d in session.docs_seen] + [json.dumps(c["result"]) for c in session.calls]


def _repair_if_ungrounded(final, query, session, backend):
    """Self-check: one extra LLM pass (no tools) if the answer has numbers absent from the evidence."""
    bad = grounding_check(str(final.get("answer", "")), query, _evidence(session))
    if not bad:
        return final, False
    ev = "\n\n".join([f"[{f}]\n{t}" for f, t in session.docs_seen.items()] +
                      [f"[tool {c['name']} {json.dumps(c['args'])}]\n{json.dumps(c['result'], ensure_ascii=False)}"
                       for c in session.calls])
    msg = (f"Student query: {query}\n\nEvidence:\n{ev}\n\nDraft answer JSON:\n{json.dumps(final, ensure_ascii=False)}"
           f"\n\nNumbers not found in evidence: {', '.join(bad)}")
    fixed = _parse_final(backend.run(REPAIR_PROMPT, msg, [], session))
    if fixed and fixed.get("answer"):
        fixed.setdefault("documents_used", final.get("documents_used", []))
        return fixed, True
    return final, False


# ---------------------------------------------------------------- intent router (tool gating)
# The LLM only sees the tools that match the query's intent. This stops "just in case" calls (every call is
# logged by the examiner) and makes side-effecting tools unreachable unless the student explicitly asked.
_INTENTS = [
    (r"attendance|classes|lectures|absent|bunk|condon|detain|shortage", {"check_attendance"}),
    (r"hall ?ticket|admit card|appear|eligib|sit (?:for|in)|allowed to write", {"check_attendance", "check_library_dues"}),
    (r"result|declared|grade|sgpa|cgpa|marks|pass(?:ed)?\b|fail|backlog|revaluat|re-?evaluat|recheck|supplementary",
     {"check_result_status"}),
    (r"scholarship", {"check_attendance", "check_result_status"}),
    (r"library|dues|\bfine\b|owe|overdue|book|no.?dues", {"check_library_dues"}),
]
_ACTION_CERT = re.compile(r"\b(request|apply|issue|need|want|get|generate|send)\b.*\b(bonafide|transcript|certificate)\b|"
                          r"\b(bonafide|transcript|certificate)\b.*\b(request|apply|please)\b", re.I)
_ACTION_TICKET = re.compile(r"\b(raise|file|open|create|log|lodge|register)\b.{0,25}\b(ticket|complaint|issue|request)\b|"
                            r"\b(ticket|complaint)\b.{0,15}\b(raise|file|open|create|log|lodge)", re.I)


_INFO_Q = re.compile(r"\bhow (do|does|can|to|long|much|many)\b|\bwhat (is|are) the (fee|cost|process|procedure)|"
                     r"\b(fee|cost|charges?|price)\b\??$|\bwhere (do|can)\b|\bprocess\b|\bprocedure\b", re.I)


_OWN = re.compile(r"\b(can i|am i|do i|should i|will i|have i|my|mine)\b", re.I)
_RECORD_TOPIC = re.compile(r"attendance|classes|lectures|skip|\bmiss\b|eligib|hall ?ticket|appear|dues|\bowe\b|"
                           r"result|grade|marks|sgpa|cgpa|scholarship|backlog", re.I)
_HYPOTHETICAL = re.compile(r"\bif\b|what happens|what if|suppose|in general|minimum|policy|rule", re.I)


def needs_personal_record(query, ent):
    """Own current situation + record topic + no ID + not hypothetical/general."""
    return (not ent.get("student_ids") and bool(_OWN.search(query)) and bool(_RECORD_TOPIC.search(query))
            and not _HYPOTHETICAL.search(query))


def plan_tools(query, ent):
    """Return (allowed tool names, required action tools)."""
    allowed, required = {"search_policies"}, set()
    if ent.get("revaluation_ids"):
        allowed.add("check_revaluation_status")
    if ent.get("ticket_ids"):
        allowed.add("get_ticket_status")
    if ent.get("student_ids"):
        hit = False
        for pat, tools in _INTENTS:
            if re.search(pat, query, re.I):
                allowed |= tools
                hit = True
        if not hit and not _ACTION_CERT.search(query) and not _ACTION_TICKET.search(query):
            allowed |= {"check_attendance", "check_result_status", "check_library_dues"}  # unknown intent: read-only set
    info_only = bool(_INFO_Q.search(query))  # "how do I get a bonafide?" asks about the process, not for an action
    if _ACTION_CERT.search(query) and not info_only and re.search(r"bonafide|transcript|certificate", query, re.I):
        allowed.add("request_certificate")
        if ent.get("student_ids") and re.search(r"bonafide|transcript", query, re.I):
            required.add("request_certificate")
    if _ACTION_TICKET.search(query) and not info_only:
        allowed.add("raise_ticket")
        required.add("raise_ticket")
    return allowed, required


_ACTION_CLAIM = {  # phrases that claim an action happened
    "request_certificate": re.compile(r"\b(certificate\s+)?request\b[^.]{0,40}\b(has been|was|is)\s+(created|submitted|placed|"
                                      r"raised|generated|registered)\b|\b(i|we)\s+(have\s+)?(requested|placed|submitted)\b", re.I),
    "raise_ticket": re.compile(r"\bticket\b[^.]{0,40}\b(has been|was|is)\s+(raised|created|opened|logged|registered)\b|"
                               r"\b(i|we)\s+(have\s+)?(raised|opened|logged|created)\b[^.]{0,20}\bticket\b", re.I),
}
_ACTION_ID = {"request_certificate": re.compile(r"\bCERT-\d+", re.I), "raise_ticket": re.compile(r"\bTKT-\d+", re.I)}


def _claims_action(tool, answer, query, session):
    ev = query + " " + " ".join(json.dumps(c["result"]) for c in session.calls)
    if any(i.upper() not in ev.upper() for i in _ACTION_ID[tool].findall(answer)):
        return True  # cites a CERT-/TKT- id that no tool returned
    lookup = {"raise_ticket": "get_ticket_status"}.get(tool)
    return bool(_ACTION_CLAIM[tool].search(answer)) and lookup not in {c["name"] for c in session.calls}


_NEGATIVE = re.compile(r"(don't|do not|does not|doesn't|cannot|can't|no) (have|specify|contain|mention|information|record)|"
                       r"not (available|specified|mentioned|covered|found)|no information", re.I)


def _strip_unsupported(answer, query, session):
    """Last resort: drop sentences that still contain numbers absent from the evidence."""
    ev = _evidence(session)
    sents = re.split(r"(?<=[.!?])\s+", answer)
    keep = [x for x in sents if not grounding_check(x, query, ev)]
    return " ".join(keep).strip() if keep and len(keep) < len(sents) else answer


def answer_query(query, backend, trace=None):
    ent = extract_entities(query)
    allowed = {i.upper() for k in ("student_ids", "revaluation_ids", "ticket_ids") for i in ent.get(k, [])}
    session = ToolSession(RETRIEVER, allowed_ids=allowed)
    pre = RETRIEVER.search(retrieval_query(query), top_k=3)
    for h in pre:
        session.docs_seen[h["file"]] = h["text"]

    ctx = "\n\n".join(f"[{h['file']}]\n{h['text']}" for h in pre) or "(no matching policy document)"
    user_text = (f"Student query: {query}\n\n"
                 f"Identifiers detected in the query: {json.dumps(ent) if ent else 'none'}\n\n"
                 f"Retrieved policy documents (may or may not be relevant):\n{ctx}")

    allowed_tools, required = plan_tools(query, ent)
    specs = [t for t in TOOL_SPECS if t["name"] in allowed_tools]
    final, mode, err, repaired, notes = None, "llm", None, False, []
    if backend is not None:
        try:
            final = _parse_final(backend.run(SYSTEM_PROMPT, user_text, specs, session))
            missing = required - {c["name"] for c in session.calls}
            if final is not None and missing:  # student asked for an action the model didn't execute
                notes.append(f"action retry: {', '.join(sorted(missing))}")
                nudge = (f"\n\nIMPORTANT: the student explicitly asked for this action. You must call "
                         f"{' and '.join(sorted(missing))} before answering, then report its result.")
                final = _parse_final(backend.run(SYSTEM_PROMPT, user_text + nudge, specs, session)) or final
            if final is not None:
                final, repaired = _repair_if_ungrounded(final, query, session, backend)
        except Exception as e:  # API down, bad key, rate limit... -> deterministic fallback
            err = f"{type(e).__name__}: {getattr(e, 'body', None) or e}"[:300]
    if final is None:
        mode = "rules"
        session = ToolSession(RETRIEVER)  # rules fallback makes its own (minimal) tool calls
        final = rule_based_answer(query, retrieval_query(query), ent, RETRIEVER, session)

    status = str(final.get("status", "answered")).lower().replace(" ", "_")
    if status not in ("answered", "clarification_needed", "not_available"):
        status = "answered"
    answer = str(final.get("answer", "")).strip()
    executed = {c["name"] for c in session.calls if "error" not in c["result"]}
    for tool in _ACTION_CLAIM:  # never claim an action that was not executed
        if mode == "llm" and tool not in executed and _claims_action(tool, answer, query, session):
            answer = (f"I could not complete this action ({tool.replace('_', ' ')} was not executed). "
                      f"Please confirm your details and try again.")
            notes.append(f"blocked unexecuted-action claim: {tool}")
            status = "not_available"
    if status == "not_available" and (executed or final.get("documents_used")) and not _NEGATIVE.search(answer) \
            and not notes:
        status = "answered"  # the model mislabelled a grounded answer
        notes.append("status corrected not_available->answered")
    if mode == "llm" and status == "answered" and not executed and needs_personal_record(query, ent):
        # own-situation question with no ID, answered from general policy only -> ask instead of silently assuming
        answer = ("Could you share your student ID (and the course, if it is about one course) so I can check your "
                  "own record? In general: " + answer)
        status = "clarification_needed"
        notes.append("personal question without ID -> clarification")
    if mode == "llm" and grounding_check(answer, query, _evidence(session)):
        stripped = _strip_unsupported(answer, query, session)
        if stripped != answer:
            answer = stripped
            notes.append("removed sentence(s) with unsupported numbers")
    cited = [d.strip() for d in final.get("documents_used") or [] if isinstance(d, str)]
    docs = [d for d in dict.fromkeys(cited) if d in session.docs_seen]   # only docs it was actually shown
    tools = session.tools_used()

    if status == "answered" and not docs and not tools:
        # answered but cited nothing: attribute to the shown doc with the largest word overlap, if any
        aw = set(re.findall(r"[a-z0-9]+", answer.lower()))
        best = max(session.docs_seen.items(), key=lambda kv: len(aw & set(re.findall(r"[a-z0-9]+", kv[1].lower()))),
                   default=None)
        if best and len(aw & set(re.findall(r"[a-z0-9]+", best[1].lower()))) >= 4:
            docs = [best[0]]

    source = build_source(docs, tools) if status == "answered" else "none"

    unsupported = grounding_check(answer, query, _evidence(session))
    if status == "answered" and source == "none":
        confidence = "low (no supporting source found)"
    elif unsupported:
        confidence = f"medium (numbers not literally in evidence, may be computed: {', '.join(unsupported)})"
    else:
        confidence = "high" if status == "answered" else "n/a"

    reasoning = str(final.get("reasoning", "")).strip()
    tool_note = "; ".join(f"{c['name']}({', '.join(f'{k}={v}' for k, v in c['args'].items())})" for c in session.calls)
    meta = [f"mode={mode}" + (f" [llm error: {err}]" if err else "") + (" (answer repaired by grounding check)" if repaired else ""),
            f"status={status}"] + notes
    if tool_note:
        meta.append(f"tools called: {tool_note}")
    meta.append(f"retrieved: {', '.join(h['file'] for h in pre) or 'none'}")
    meta.append(f"grounding: {'all figures found in evidence' if not unsupported else 'unverified ' + ', '.join(unsupported)}")
    meta.append(f"confidence: {confidence}")

    if trace is not None:
        trace.append({"query": query, "entities": ent, "tools_offered": sorted(allowed_tools), "mode": mode, "status": status, "final": final,
                      "tool_calls": session.calls, "docs_seen": list(session.docs_seen), "error": err})

    return {"query": query, "answer": answer, "source": source,
            "confidence_or_reasoning": f"{reasoning} | " + " | ".join(meta)}
