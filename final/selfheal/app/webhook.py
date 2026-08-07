"""GitHub App front door: a thin Flask server that receives workflow_run
webhooks and hands failed runs to the same pipeline the watcher workflow uses.

Local development pairs this with a smee.io tunnel:
    npx smee-client --url https://smee.io/<channel> --target http://127.0.0.1:8000/webhook
"""

import hashlib
import hmac
import threading

from flask import Flask, jsonify, request

from ..config import Settings


def _signature_valid(secret: str, payload: bytes, header: str | None) -> bool:
    if not secret:
        return True  # dev mode: no secret configured
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header.removeprefix("sha256="), expected)


def create_app(settings: Settings) -> Flask:
    app = Flask("selfheal")

    @app.get("/healthz")
    def healthz():
        return jsonify(ok=True)

    @app.post("/webhook")
    def webhook():
        if not _signature_valid(
            settings.github_webhook_secret, request.data, request.headers.get("X-Hub-Signature-256")
        ):
            return jsonify(error="invalid signature"), 401
        event = request.headers.get("X-GitHub-Event", "")
        payload = request.get_json(silent=True) or {}
        if event != "workflow_run":
            return jsonify(ignored=event), 200
        run = payload.get("workflow_run", {})
        if payload.get("action") != "completed" or run.get("conclusion") != "failure":
            return jsonify(ignored=f"{payload.get('action')}/{run.get('conclusion')}"), 200

        repo = payload["repository"]["full_name"]
        run_id = run["id"]

        # Heal in a background thread — webhook deliveries time out in 10s.
        def _heal():
            from ..pipeline import heal_run

            try:
                result = heal_run(settings, repo, run_id)
                app.logger.info("healed %s run %s: %s", repo, run_id, result.get("outcome"))
            except Exception:
                app.logger.exception("healing %s run %s failed", repo, run_id)

        threading.Thread(target=_heal, daemon=True).start()
        return jsonify(accepted=True, repo=repo, run_id=run_id), 202

    return app
