"""Branch Services Portal: a small demo app that gives the network real traffic.

Pages:  /            home with request counts and branches
        /requests    list of requests and the new request form
API:    see README.md (API section)

Security rules built into the app:
* All SQL is parameterized (see db.py).
* Input is validated in services.py before it reaches the database.
* The public path is read-only. A request that came through the public load
  balancer carries the X-Amzn-Trace-Id header that the ALB always adds, and
  the app refuses writes that carry it. Staff reach the app hosts directly
  from the office or the VPN, so their requests do not have this header.
* Errors never show stack traces. Every error has a request ID that is also
  written to the log.
"""
import json
import logging
import os
import urllib.request
import uuid

from flask import Flask, g, jsonify, render_template, request

from db import Database
from services import ApiError, RequestService

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("portal")


def create_app(config=None):
    app = Flask(__name__)
    app.config.update(
        DB_HOST=os.environ.get("DB_HOST", ""),
        DB_NAME=os.environ.get("DB_NAME", "depi_app"),
        DB_USER=os.environ.get("DB_USER", ""),
        DB_PASSWORD=os.environ.get("DB_PASSWORD", ""),
        DB_SSL_CA=os.environ.get("DB_SSL_CA", ""),
        SQLITE_PATH=os.environ.get("SQLITE_PATH", "portal.db"),
        DIRECTORY_URL=os.environ.get("DIRECTORY_URL", ""),
        MAX_CONTENT_LENGTH=16 * 1024,  # refuse bodies larger than 16 KB
    )
    app.config.update(config or {})

    db = Database(app.config)
    if db.is_sqlite:
        db.init_sqlite()
    service = RequestService(db)

    # ---------- request hooks ----------
    @app.before_request
    def start_request():
        g.request_id = uuid.uuid4().hex[:8]
        is_write = request.method in ("POST", "PATCH", "PUT", "DELETE")
        if is_write and request.headers.get("X-Amzn-Trace-Id"):
            raise ApiError(403, "EXTERNAL_WRITE",
                           "Changes are accepted only from the office network or the VPN.")

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = "default-src 'self'"
        response.headers["X-Request-Id"] = g.get("request_id", "-")
        return response

    # ---------- error handling ----------
    def error_response(status, code, message):
        log.warning("request_id=%s status=%s code=%s path=%s",
                    g.get("request_id"), status, code, request.path)
        body = {"error": {"code": code, "message": message, "request_id": g.get("request_id")}}
        return jsonify(body), status

    @app.errorhandler(ApiError)
    def handle_api_error(err):
        return error_response(err.status, err.code, err.message)

    @app.errorhandler(404)
    def handle_404(_err):
        return error_response(404, "NOT_FOUND", "Page not found.")

    @app.errorhandler(405)
    def handle_405(_err):
        return error_response(405, "METHOD_NOT_ALLOWED", "Method not allowed.")

    @app.errorhandler(413)
    def handle_413(_err):
        return error_response(413, "TOO_LARGE", "Request body is too large.")

    @app.errorhandler(Exception)
    def handle_unexpected(err):
        log.exception("request_id=%s unexpected error: %s", g.get("request_id"), err)
        return error_response(500, "SERVER_ERROR", "Something went wrong on our side.")

    def json_body():
        data = request.get_json(silent=True)
        if data is None:
            raise ApiError(400, "VALIDATION", "Body must be JSON with Content-Type application/json.")
        return data

    # ---------- pages ----------
    @app.get("/")
    def home():
        return render_template("home.html", counts=service.counts(),
                               branches=service.list_branches(),
                               latest=service.list_requests()[:5])

    @app.get("/requests")
    def requests_page():
        status = request.args.get("status") or None
        return render_template("requests.html", requests=service.list_requests(status),
                               branches=service.list_branches(), status=status)

    # ---------- API ----------
    @app.get("/health")
    def health():
        ok = db.ping()
        return jsonify({"status": "ok" if ok else "degraded", "db": ok}), 200 if ok else 503

    @app.get("/api/branches")
    def api_branches():
        return jsonify(service.list_branches())

    @app.get("/api/requests")
    def api_list():
        try:
            page = int(request.args.get("page", 1))
        except ValueError:
            raise ApiError(400, "BAD_FILTER", "Page must be a number.")
        return jsonify(service.list_requests(request.args.get("status") or None, page))

    @app.get("/api/requests/<int:request_id>")
    def api_get(request_id):
        return jsonify(service.get_request(request_id))

    @app.post("/api/requests")
    def api_create():
        new_id = service.create(json_body())
        return jsonify({"request_id": new_id, "status": "open"}), 201

    @app.patch("/api/requests/<int:request_id>")
    def api_patch(request_id):
        return jsonify(service.update_status(request_id, json_body()))

    @app.get("/api/directory")
    def api_directory():
        """Read the IT contact list from the provider VPC through PrivateLink."""
        url = app.config["DIRECTORY_URL"]
        if not url:
            raise ApiError(503, "NOT_CONFIGURED", "The directory service is not connected.")
        try:
            with urllib.request.urlopen(url.rstrip("/") + "/v1/directory", timeout=3) as resp:
                return jsonify(json.loads(resp.read().decode("utf-8")))
        except Exception:
            raise ApiError(502, "DIRECTORY_DOWN", "The directory service did not answer.")

    return app


if __name__ == "__main__":
    # Local run only. In AWS the app is started by gunicorn through wsgi.py.
    create_app().run(host="127.0.0.1", port=8000)
