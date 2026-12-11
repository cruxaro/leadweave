import hmac
import secrets
from datetime import date
from threading import Lock

from flask import Flask, abort, jsonify, redirect, render_template, request, session, url_for
from pydantic import ValidationError
from werkzeug.exceptions import HTTPException, SecurityError

from .model import MAX_INPUT, Event, Network, Scenario, strict_json
from .planner import compile_inputs

RUN_SLOT = Lock()


def app_for(store, hosts=("127.0.0.1",)):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=secrets.token_bytes(32),
        TRUSTED_HOSTS=list(hosts),
        MAX_CONTENT_LENGTH=MAX_INPUT + 4096,
        MAX_FORM_MEMORY_SIZE=MAX_INPUT + 4096,
        MAX_FORM_PARTS=20,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Strict",
    )

    @app.template_filter()
    def money(value):
        return f"${value // 100:,}.{value % 100:02d}" if value >= 0 else "−" + money(-value)

    @app.context_processor
    def _csrf_input():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return {"csrf": session["csrf"]}

    @app.before_request
    def enforce_csrf():
        if request.method == "POST":
            expected = session.get("csrf", "")
            submitted = request.form.get("csrf", "")
            if (
                not expected
                or not submitted.isascii()
                or not hmac.compare_digest(expected, submitted)
            ):
                abort(403, "Refresh the page before submitting this request.")

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; "
            "base-uri 'none'; frame-ancestors 'none'"
        )
        return response

    @app.errorhandler(SecurityError)
    def invalid_host(_):
        return app.response_class("Invalid workspace host.\n", status=400, mimetype="text/plain")

    @app.errorhandler(HTTPException)
    def http_error(error):
        return render_template("error.html", title=error.name, detail=error.description), error.code

    @app.errorhandler(ValidationError)
    @app.errorhandler(ValueError)
    def invalid(error):
        detail = str(error)
        if isinstance(error, ValidationError):
            first = error.errors(include_input=False, include_url=False)[0]
            detail = ".".join(map(str, first["loc"])) + " " + first["msg"]
        return render_template("error.html", title="Check the planning inputs", detail=detail), 400

    @app.errorhandler(KeyError)
    def missing(_):
        return render_template(
            "error.html",
            title="Record unavailable",
            detail="Select a saved network or scenario from the workspace.",
        ), 404

    @app.errorhandler(ArithmeticError)
    def invariant(_):
        app.logger.error("Solver result failed independent integer audit")
        return render_template(
            "error.html",
            title="Plan could not be verified",
            detail="The solver result did not satisfy its allocation checks.",
        ), 503

    @app.get("/")
    def home():
        snapshots, runs = store.recent()
        return render_template(
            "home.html", title="Planning workspace", snapshots=snapshots, runs=runs
        )

    @app.post("/network")
    def upload():
        file = request.files.get("network")
        if file is None:
            abort(400, "Select a network JSON file.")
        network = Network.model_validate(strict_json(file.stream.read(MAX_INPUT + 1)))
        return redirect(url_for("network", key=store.import_network(network)), code=303)

    @app.get("/network/<key>")
    def network(key):
        data = store.network(key)
        _, runs = store.recent(key)
        return render_template(
            "network.html",
            title=data.name,
            network=data,
            key=key,
            runs=runs,
            today=data.start.isoformat(),
        )

    @app.get("/network/<key>/input.json")
    def original(key):
        return jsonify(store.network(key).model_dump(mode="json"))

    @app.post("/network/<key>/run")
    def new_scenario(key):
        form = request.form
        spend = form.get("spend_limit", "")
        known = date.fromisoformat(form.get("known_on", ""))
        events = ()
        if form.get("supplier"):
            events = (
                Event(
                    id="scenario-override",
                    supplier=form["supplier"],
                    start=int(form.get("week_start", "")),
                    end=int(form.get("week_end", "")),
                    availability=int(form.get("remaining", "")),
                    observed=known,
                ),
            )
        scenario = Scenario(
            name=form.get("name", ""),
            known_on=known,
            allow_alternates=form.get("alternates") == "yes",
            lead=form.get("lead", "median"),
            demand=form.get("demand", "point"),
            spend_limit=int(spend) if spend else None,
            min_service=int(form.get("service", "0")),
            events=events,
        )
        acquired = RUN_SLOT.acquire(blocking=False)
        if not acquired:
            abort(409, "A scenario is already solving. Retry once it finishes.")
        try:
            run, result = store.create(key, scenario)
        finally:
            RUN_SLOT.release()
        if result["status"] not in ("optimal", "infeasible"):
            return render_template(
                "error.html", title="Scenario did not finish", detail=result["detail"]
            ), 503
        return redirect(url_for("detail", run=run), code=303)

    @app.get("/run/<run>")
    def detail(run):
        item = store.run(run)
        data = store.network(item["network"])
        _, choices = store.recent(item["network"])
        result = item["result"]
        events = compile_inputs(data, item["scenario"]).active_events
        return render_template(
            "run.html",
            title=item["name"],
            run=item,
            network=data,
            result=result,
            choices=[row for row in choices if row["id"] != run],
            events=events,
        )

    @app.get("/run/<run>/record.json")
    def record(run):
        item = store.run(run)
        return jsonify(
            network=store.network(item["network"]).model_dump(mode="json"),
            scenario=item["scenario"].model_dump(mode="json"),
            result=item["result"],
        )

    @app.get("/compare")
    def compare():
        left = store.run(request.args.get("left", ""))
        right = store.run(request.args.get("right", ""))
        if left["network"] != right["network"]:
            abort(400, "Compare scenarios from the same network snapshot.")
        data = store.network(left["network"])
        a, b = left["result"], right["result"]
        deltas = None
        if a["status"] == b["status"] == "optimal":
            deltas = {
                name: b["totals"][name] - a["totals"][name]
                for name in ("purchase", "holding", "shortage", "served", "objective")
            }
        return render_template(
            "compare.html",
            title="Scenario comparison",
            left=left,
            right=right,
            a=a,
            b=b,
            deltas=deltas,
            network=data,
        )

    return app
