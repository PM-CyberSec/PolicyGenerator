"""Stage 5: Access testing, incident exercise & quiz.

Builds an editable 4x5 access-control matrix (4 roles x 5 resources) with 3
logic rules, runs 6 automated Pass/Fail access tests against it, and provides a
mock incident-response timeline plus a 5-question security awareness quiz.
"""
from __future__ import annotations

from .. import config

_PERMS = ["read", "write", "modify", "delete", "approve"]


def _cell(**perms) -> dict:
    return {p: bool(perms.get(p, False)) for p in _PERMS}


def default_matrix():
    """Return {role: {resource: {perm: bool}}} for 4 roles x 5 resources."""
    roles = config.ACCESS_ROLES_DEFAULT
    resources = config.ACCESS_RESOURCES_DEFAULT
    # resource index order: Customer Data, Financial Records, HR Records, System Config, Audit Logs
    m = {r: {} for r in roles}
    for res in resources:
        m["Admin"][res] = _cell(read=1, write=1, modify=1, delete=1, approve=1)
        m["Manager"][res] = _cell(read=1, write=1, modify=1, approve=1) if res != "System Config" else _cell(read=1)
        m["Employee"][res] = _cell(read=1, write=1) if res in ("Customer Data", "HR Records") else (
            _cell(read=1) if res == "Financial Records" else _cell())
        m["Auditor"][res] = _cell(read=1)
    # System Config: only Admin may write.
    m["Manager"]["System Config"] = _cell(read=1)
    return m


def _as_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return False


def validate_matrix(matrix: dict) -> dict:
    """Validate and normalise an access matrix submitted by the UI/API.

    Returns a fresh 4x5 matrix containing only the configured roles/resources
    and boolean permissions. Raises ``ValueError`` for a non-object payload.
    """
    if not isinstance(matrix, dict):
        raise ValueError("matrix must be an object")
    roles = config.ACCESS_ROLES_DEFAULT
    resources = config.ACCESS_RESOURCES_DEFAULT
    normalized = {}
    for role in roles:
        role_cell = matrix.get(role)
        if role_cell is None:
            role_cell = {}
        if not isinstance(role_cell, dict):
            raise ValueError(f"matrix['{role}'] must be an object")
        normalized[role] = {}
        for resource in resources:
            resource_cell = role_cell.get(resource)
            if resource_cell is None:
                resource_cell = {}
            if not isinstance(resource_cell, dict):
                raise ValueError(f"matrix['{role}']['{resource}'] must be an object")
            normalized[role][resource] = {
                perm: _as_bool(resource_cell.get(perm, False))
                for perm in _PERMS
            }
    return normalized


def logic_rules(matrix: dict) -> list[dict]:
    """Return the 3 access-control logic rules evaluated against the matrix."""
    return [
        {"id": "RULE-1", "name": "Auditor is read-only",
         "description": "The Auditor role must not have write, modify, delete or approve on any resource."},
        {"id": "RULE-2", "name": "Financial approval restricted",
         "description": "Only Admin or Manager may approve Financial Records."},
        {"id": "RULE-3", "name": "Audit log integrity (separation of duties)",
         "description": "No single non-Admin role may both write and delete Audit Logs."},
    ]


def run_tests(matrix: dict) -> list[dict]:
    """Run 6 automated Pass/Fail access tests against the matrix."""
    roles = config.ACCESS_ROLES_DEFAULT
    resources = config.ACCESS_RESOURCES_DEFAULT
    tests = []

    def has(role, resource, perm):
        return bool(matrix.get(role, {}).get(resource, {}).get(perm))

    # 1) Admin has full read access everywhere.
    t1 = all(has("Admin", res, "read") for res in resources)
    tests.append({
        "id": "T-1", "name": "Admin can read all resources",
        "type": "Automated", "passed": t1,
        "detail": "Admin.read is true for every resource." if t1 else "Admin is missing read on some resource.",
    })

    # 2) Auditor is read-only (Rule 1).
    t2 = all(not any(has("Auditor", res, p) for p in ("write", "modify", "delete", "approve"))
             for res in resources)
    tests.append({
        "id": "T-2", "name": "Auditor is read-only (Rule 1)",
        "type": "Automated", "passed": t2,
        "detail": "Auditor has no write/modify/delete/approve." if t2 else "Auditor has a non-read permission.",
    })

    # 3) Only Admin/Manager approve Financial Records (Rule 2).
    approvers = [r for r in roles if has(r, "Financial Records", "approve")]
    t3 = set(approvers) <= {"Admin", "Manager"}
    tests.append({
        "id": "T-3", "name": "Financial approval restricted (Rule 2)",
        "type": "Automated", "passed": t3,
        "detail": f"Approvers of Financial Records: {approvers or 'none'} (expected subset of Admin/Manager).",
    })

    # 4) Employee cannot delete Audit Logs.
    t4 = not has("Employee", "Audit Logs", "delete")
    tests.append({
        "id": "T-4", "name": "Employee cannot delete Audit Logs",
        "type": "Automated", "passed": t4,
        "detail": "Employee.delete on Audit Logs is false." if t4 else "Employee can delete Audit Logs.",
    })

    # 5) Audit-log write+delete separation (Rule 3).
    violators = [r for r in roles if r != "Admin"
                 and has(r, "Audit Logs", "write") and has(r, "Audit Logs", "delete")]
    t5 = not violators
    tests.append({
        "id": "T-5", "name": "Audit log write/delete separation (Rule 3)",
        "type": "Automated", "passed": t5,
        "detail": "No non-Admin role both writes and deletes Audit Logs." if t5
                  else f"Violation by: {violators}.",
    })

    # 6) Least privilege: Employee has no approve anywhere.
    emp_approvals = [res for res in resources if has("Employee", res, "approve")]
    t6 = not emp_approvals
    tests.append({
        "id": "T-6", "name": "Least privilege: Employee cannot approve",
        "type": "Automated", "passed": t6,
        "detail": "Employee has no approve permission." if t6
                  else f"Employee can approve: {emp_approvals}.",
    })

    return tests


def incident_timeline() -> dict:
    """A mock incident-response timeline for the incident exercise."""
    return {
        "id": "INC-001",
        "title": "Ransomware detected on a corporate endpoint",
        "severity": "High",
        "status": "Contained",
        "is_exercise": True,
        "events": [
            {"time": "T+0h", "phase": "Detect", "action": "EDR alert on endpoint; SOC logs incident.", "owner": "SOC Analyst"},
            {"time": "T+1h", "phase": "Classify", "action": "Severity set to High; incident owner assigned.", "owner": "Incident Manager"},
            {"time": "T+2h", "phase": "Contain", "action": "Endpoint isolated from network; credentials revoked.", "owner": "IT Operations"},
            {"time": "T+6h", "phase": "Eradicate", "action": "Malware removed; root cause identified (phishing attachment).", "owner": "Security Team"},
            {"time": "T+12h", "phase": "Recover", "action": "System restored from clean backup; integrity verified.", "owner": "IT Operations"},
            {"time": "T+24h", "phase": "Notify", "action": "PDPL Art. 15 assessment: no personal data exfiltrated; no notification required.", "owner": "DPO"},
            {"time": "T+72h", "phase": "Review", "action": "Post-incident review completed; awareness training reinforced.", "owner": "CISO"},
        ],
    }


def awareness_quiz() -> dict:
    """A 5-question security awareness quiz with answers and explanations."""
    return {
        "id": "QUIZ-001",
        "title": "Security Awareness Quiz",
        "questions": [
            {"id": 1, "question": "You receive an email asking you to urgently reset your password via a link. What should you do?",
             "options": ["Click the link quickly", "Verify the sender and report to security", "Reply with your password", "Forward to colleagues"],
             "correct_index": 1, "explanation": "Verify the sender through a known channel and report phishing; never click unverified links."},
            {"id": 2, "question": "Which data classification requires the strongest protection?",
             "options": ["Public", "Internal", "Confidential", "Secret / Restricted"],
             "correct_index": 3, "explanation": "Secret/Restricted data demands the highest protection and strict access control."},
            {"id": 3, "question": "What is the principle of least privilege?",
             "options": ["Everyone gets admin rights", "Users get only the access they need", "Access is never reviewed", "Only managers have access"],
             "correct_index": 1, "explanation": "Least privilege grants each user only the minimum access required for their role."},
            {"id": 4, "question": "Under Egyptian PDPL, a personal data breach must be handled by:",
             "options": ["Ignoring it if small", "Containing it and notifying as required", "Deleting all logs", "Waiting a month"],
             "correct_index": 1, "explanation": "PDPL requires breaches to be contained and reported to data subjects/authorities as required (Art. 14-15)."},
            {"id": 5, "question": "Which is the safest way to store passwords?",
             "options": ["Plain text in a spreadsheet", "Shared via email", "Salted hashes with a strong KDF", "Base64 encoded"],
             "correct_index": 2, "explanation": "Passwords must be stored as salted hashes using a strong key-derivation function."},
        ],
    }


def grade_quiz(answers: dict) -> dict:
    """Grade a quiz submission. answers = {question_id: selected_index}."""
    if not isinstance(answers, dict):
        answers = {}
    quiz = awareness_quiz()
    results = []
    score = 0
    for q in quiz["questions"]:
        selected = answers.get(str(q["id"]), answers.get(q["id"]))
        selected_index = None
        if selected is not None and not isinstance(selected, bool):
            try:
                selected_index = int(selected)
            except (TypeError, ValueError):
                selected_index = None
        correct = (selected_index is not None
                   and selected_index == q["correct_index"])
        if correct:
            score += 1
        results.append({"question_id": q["id"], "selected": selected,
                        "correct_index": q["correct_index"], "correct": correct,
                        "explanation": q["explanation"]})
    total = len(quiz["questions"])
    return {"score": score, "total": total, "results": results,
            "passed": score / total >= 0.6 if total else False,
            "percent": round(score / total * 100, 1) if total else 0.0}


def build(schema: dict) -> dict:
    """Build the full Stage-5 bundle."""
    matrix = default_matrix()
    tests = run_tests(matrix)
    return {
        "matrix": matrix,
        "roles": config.ACCESS_ROLES_DEFAULT,
        "resources": config.ACCESS_RESOURCES_DEFAULT,
        "permissions": _PERMS,
        "rules": logic_rules(matrix),
        "tests": tests,
        "tests_passed": sum(1 for t in tests if t["passed"]),
        "tests_total": len(tests),
        "incident": incident_timeline(),
        "quiz": awareness_quiz(),
    }