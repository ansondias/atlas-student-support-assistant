"""Mock backend for the Atlas Student Academic & Exam Support Assistant. All data is fictional. State lives in memory for one run."""
import itertools

_ATTENDANCE = {
    "S2001": {"name": "Ananya Joshi", "courses": {"Data Structures": 88, "DBMS": 71, "Operating Systems": 79, "Computer Networks": 84}},
    "S2002": {"name": "Vikram Rao", "courses": {"Data Structures": 62, "DBMS": 58, "Operating Systems": 80, "Computer Networks": 90}},
    "S2003": {"name": "Meera Desai", "courses": {"Data Structures": 92, "DBMS": 88, "Operating Systems": 90, "Computer Networks": 91}},
    "S2004": {"name": "Arjun Singh", "courses": {"Data Structures": 90, "DBMS": 85, "Operating Systems": 74, "Computer Networks": 68}},
}
_RESULTS = {
    ("S2001", 3): {"status": "Declared", "declared_days_ago": 3, "grades": {"Data Structures": "A+", "DBMS": "B+", "Operating Systems": "A", "Computer Networks": "F"}, "sgpa": 6.0},
    ("S2002", 3): {"status": "Not Declared", "last_exam_days_ago": 12},
    ("S2003", 3): {"status": "Declared", "declared_days_ago": 10, "grades": {"Data Structures": "O", "DBMS": "A+", "Operating Systems": "O", "Computer Networks": "A+"}, "sgpa": 9.5},
}
_REVALS = {
    "REV-3001": {"student_id": "S2004", "course": "Operating Systems", "status": "Under Evaluation", "submitted_working_days_ago": 5},
    "REV-3002": {"student_id": "S2002", "course": "Computer Networks", "status": "Completed", "marks_before": 38, "marks_after": 44, "grade_before": "F", "grade_after": "C"},
}
_LIBRARY = {
    "S2001": {"dues_inr": 0, "details": "No dues."},
    "S2002": {"dues_inr": 150, "details": "2 books overdue by 15 days (Rs 5 per day per book)."},
    "S2003": {"dues_inr": 0, "details": "No dues."},
    "S2004": {"dues_inr": 1450, "details": "1 lost book: Operating System Concepts (price Rs 625)."},
}
_CERTS = {"bonafide": {"fee_inr": 100, "working_days": 2}, "transcript": {"fee_inr": 500, "working_days": 7}}
_TICKETS = {"TKT-7001": {"status": "Open", "assigned_to": "Examination Cell", "category": "Exam", "created_days_ago": 3},
            "TKT-7002": {"status": "Resolved", "assigned_to": "Academic Office", "category": "Attendance", "created_days_ago": 11}}
_cert_counter = itertools.count(8101); _tkt_counter = itertools.count(7101)

def _sid(s): return str(s).strip().upper()

def check_attendance(student_id: str) -> dict:
    s = _ATTENDANCE.get(_sid(student_id))
    if not s: return {"found": False, "message": f"No student found with ID {student_id}."}
    avg = round(sum(s["courses"].values()) / len(s["courses"]), 1)
    return {"found": True, "student_id": _sid(student_id), "name": s["name"], "course_attendance_percent": s["courses"], "overall_percent": avg, "updated": "last Monday"}

def check_result_status(student_id: str, semester: int = 3) -> dict:
    r = _RESULTS.get((_sid(student_id), int(semester)))
    if not r: return {"found": False, "message": f"No result record for {student_id}, semester {semester}."}
    return {"found": True, "student_id": _sid(student_id), "semester": int(semester), **r}

def check_revaluation_status(request_id: str) -> dict:
    r = _REVALS.get(str(request_id).strip().upper())
    if not r: return {"found": False, "message": f"No revaluation request found with ID {request_id}."}
    return {"found": True, "request_id": str(request_id).strip().upper(), **r}

def check_library_dues(student_id: str) -> dict:
    d = _LIBRARY.get(_sid(student_id))
    if not d: return {"found": False, "message": f"No student found with ID {student_id}."}
    return {"found": True, "student_id": _sid(student_id), **d}

def request_certificate(student_id: str, certificate_type: str) -> dict:
    if _sid(student_id) not in _ATTENDANCE: return {"success": False, "message": f"No student found with ID {student_id}."}
    c = _CERTS.get(str(certificate_type).strip().lower())
    if not c: return {"success": False, "message": f"Unknown certificate type '{certificate_type}'. Valid types: {sorted(_CERTS)}."}
    return {"success": True, "request_id": f"CERT-{next(_cert_counter)}", "certificate_type": str(certificate_type).lower(), **c, "status": "Requested - pay the fee on the portal to start processing"}

def raise_ticket(category: str, description: str, student_id: str = None) -> dict:
    tid = f"TKT-{next(_tkt_counter)}"
    _TICKETS[tid] = {"status": "Open", "assigned_to": "Academic Office", "category": category, "created_days_ago": 0}
    return {"success": True, "ticket_id": tid, "status": "Open", "assigned_to": "Academic Office", "expected_response": "2 working days"}

def get_ticket_status(ticket_id: str) -> dict:
    t = _TICKETS.get(str(ticket_id).strip().upper())
    if not t: return {"found": False, "message": f"No ticket found with ID {ticket_id}."}
    return {"found": True, "ticket_id": str(ticket_id).strip().upper(), **t}
