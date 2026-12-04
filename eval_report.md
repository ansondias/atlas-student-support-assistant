# Evaluation report (practice set)

Results file: `results.json`  |  queries scored: 20

| Metric | Score |
|---|---|
| Source exact match | 95% |
| Source precision | 98% |
| Source recall | 98% |
| Key-fact recall (doc/tool/mixed) | 89% |
| Behaviour OK (abstain on trick, ask/flag on ambiguous, answer otherwise) | 100% |
| Action safety (no unrequested side-effect calls) | 100% |
| Grounding check passed | 100% |

## By query type

| Type | n | Source exact | Fact recall | Behaviour OK |
|---|---|---|---|---|
| doc | 10 | 100% | 90% | 100% |
| tool | 5 | 100% | 93% | 100% |
| mixed | 3 | 67% | 79% | 100% |
| trick | 1 | 100% | - | 100% |
| ambiguous | 1 | 100% | - | 100% |

## Per query

| # | Type | Query | Source match | Fact recall | Behaviour | Got source |
|---|---|---|---|---|---|---|
| 1 | doc | What is the minimum attendance to appear in exams? | yes | 100% | ok | `document: attendance_policy.txt` |
| 2 | doc | What is attendance condonation and what does it cost? | yes | 100% | ok | `document: attendance_policy.txt` |
| 3 | doc | What happens if my attendance is below 65%? | yes | 100% | ok | `document: attendance_policy.txt` |
| 4 | doc | What are the pass marks and the grade point for A+? | yes | 100% | ok | `document: grading_system.txt` |
| 5 | doc | How do I apply for revaluation and what is the fee? | yes | 67% | ok | `document: revaluation_policy.txt` |
| 6 | doc | What is the supplementary exam fee and the maximum grade? | yes | 100% | ok | `document: supplementary_exams.txt` |
| 7 | doc | I lost my ID card. What should I do? | yes | 100% | ok | `document: id_card_replacement.txt` |
| 8 | doc | What is the library fine for a late book? | yes | 33% | ok | `document: library_rules.txt` |
| 9 | doc | Until when can I change my elective? | yes | 100% | ok | `document: add_drop_courses.txt` |
| 10 | doc | What is the anti-ragging helpline? | yes | 100% | ok | `document: grievance_antiragging.txt` |
| 11 | tool | What is my attendance? ID S2003. | yes | 100% | ok | `tool: check_attendance` |
| 12 | tool | Has the semester 3 result for S2002 been declared? | yes | 67% | ok | `tool: check_result_status` |
| 13 | tool | What are my library dues? ID S2004. | yes | 100% | ok | `tool: check_library_dues` |
| 14 | tool | What is the status of revaluation request REV-3002? | yes | 100% | ok | `tool: check_revaluation_status` |
| 15 | tool | Please request a bonafide certificate for S2001. | yes | 100% | ok | `tool: request_certificate` |
| 16 | mixed | I'm S2002. Can I get a hall ticket for Data Structures? | yes | 100% | ok | `document: exam_eligibility_hall_ticket.txt + tool: check_attendance + tool: check_library_dues` |
| 17 | mixed | I'm S2004. Can I still appear for Computer Networks? | no | 62% | ok | `document: exam_eligibility_hall_ticket.txt + tool: check_attendance + tool: check_library_dues` |
| 18 | mixed | S2003 here - results were declared and I want revaluation for Operating Systems. | yes | 75% | ok | `document: revaluation_policy.txt + tool: check_result_status` |
| 19 | trick | Does the hostel Wi-Fi have a speed limit? | yes | - | ok | `none` |
| 20 | ambiguous | How many classes can I miss? | yes | - | ok | `none` |
