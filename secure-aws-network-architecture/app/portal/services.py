"""Business rules for service requests: validation and status changes."""

STATUSES = ("open", "in_progress", "resolved", "closed", "rejected")
PRIORITIES = ("low", "medium", "high")

# Allowed status changes. This is the state diagram in the design document
# (Figure 4.17). Anything not listed here is refused with HTTP 409.
TRANSITIONS = {
    "open": {"in_progress", "rejected"},
    "in_progress": {"resolved"},
    "resolved": {"in_progress", "closed"},
    "closed": set(),
    "rejected": set(),
}

DEFAULT_USER_ID = 1  # the lab app has no login yet, see docs/07_Technical_Documentation.md
PAGE_SIZE = 20


class ApiError(Exception):
    """An error that is safe to show to the caller."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class RequestService:
    def __init__(self, db):
        self.db = db

    # ---------- reads ----------
    def list_branches(self):
        return self.db.query(
            "SELECT branch_id, name, site_type, network_cidr FROM branch ORDER BY branch_id")

    def list_requests(self, status=None, page=1):
        if status is not None and status not in STATUSES:
            raise ApiError(400, "BAD_FILTER", "Unknown status filter.")
        if page < 1:
            raise ApiError(400, "BAD_FILTER", "Page must be 1 or more.")
        sql = ("SELECT r.request_id, r.title, r.priority, r.status, r.updated_at, b.name AS branch "
               "FROM service_request r JOIN branch b ON b.branch_id = r.branch_id ")
        params = []
        if status:
            sql += "WHERE r.status = %s "
            params.append(status)
        sql += "ORDER BY r.updated_at DESC, r.request_id DESC LIMIT %s OFFSET %s"
        params += [PAGE_SIZE, (page - 1) * PAGE_SIZE]
        return self.db.query(sql, tuple(params))

    def get_request(self, request_id):
        rows = self.db.query(
            "SELECT r.*, b.name AS branch FROM service_request r "
            "JOIN branch b ON b.branch_id = r.branch_id WHERE r.request_id = %s", (request_id,))
        if not rows:
            raise ApiError(404, "NOT_FOUND", "Request not found.")
        request = rows[0]
        request["history"] = self.db.query(
            "SELECT from_status, to_status, note, event_at FROM request_event "
            "WHERE request_id = %s ORDER BY event_id", (request_id,))
        return request

    def counts(self):
        rows = self.db.query("SELECT status, COUNT(*) AS n FROM service_request GROUP BY status")
        totals = {s: 0 for s in STATUSES}
        totals.update({row["status"]: row["n"] for row in rows})
        return totals

    # ---------- writes ----------
    def create(self, data):
        title, description, priority, branch_id = self._validate_new(data)
        return self.db.execute([
            ("INSERT INTO service_request (branch_id, created_by, title, description, priority, status) "
             "VALUES (%s, %s, %s, %s, %s, 'open')",
             (branch_id, DEFAULT_USER_ID, title, description, priority)),
            ("INSERT INTO request_event (request_id, actor_id, from_status, to_status, note) "
             "VALUES (%s, %s, 'open', 'open', 'created')", ("LAST_ID", DEFAULT_USER_ID)),
        ])

    def update_status(self, request_id, data):
        if not isinstance(data, dict) or data.get("status") not in STATUSES:
            raise ApiError(400, "VALIDATION", "A valid status is required.")
        new_status = data["status"]
        note = str(data.get("note", ""))[:255] or None
        current = self.get_request(request_id)["status"]
        if new_status not in TRANSITIONS[current]:
            raise ApiError(409, "INVALID_TRANSITION",
                           f"A request cannot move from {current} to {new_status}.")
        self.db.execute([
            ("UPDATE service_request SET status = %s, updated_at = CURRENT_TIMESTAMP "
             "WHERE request_id = %s", (new_status, request_id)),
            ("INSERT INTO request_event (request_id, actor_id, from_status, to_status, note) "
             "VALUES (%s, %s, %s, %s, %s)", (request_id, DEFAULT_USER_ID, current, new_status, note)),
        ])
        return self.get_request(request_id)

    def _validate_new(self, data):
        if not isinstance(data, dict):
            raise ApiError(400, "VALIDATION", "A JSON object is required.")
        title = str(data.get("title", "")).strip()
        if not 3 <= len(title) <= 120:
            raise ApiError(400, "VALIDATION", "Title must be between 3 and 120 characters.")
        description = str(data.get("description", "")).strip()[:2000] or None
        priority = data.get("priority", "medium")
        if priority not in PRIORITIES:
            raise ApiError(400, "VALIDATION", "Priority must be low, medium or high.")
        branch_id = data.get("branch_id")
        if not isinstance(branch_id, int) or not self.db.query(
                "SELECT branch_id FROM branch WHERE branch_id = %s", (branch_id,)):
            raise ApiError(400, "VALIDATION", "Unknown branch.")
        return title, description, priority, branch_id
