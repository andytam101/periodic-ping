from datetime import datetime, timedelta, timezone

import requests
from apscheduler.schedulers.background import BackgroundScheduler
from flask import Flask, jsonify, render_template, request
from flask_sqlalchemy import SQLAlchemy

app = Flask(__name__)
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///pings.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)
scheduler = BackgroundScheduler()


class Target(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    url = db.Column(db.String(512), unique=True, nullable=False)
    interval_seconds = db.Column(db.Integer, default=300)
    last_status = db.Column(db.Integer, nullable=True)
    last_checked = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


with app.app_context():
    db.create_all()


def ping_url(target_id):
    with app.app_context():
        target = db.session.get(Target, target_id)
        if not target:
            return

        try:
            resp = requests.get(target.url, timeout=10)
            target.last_status = resp.status_code
        except requests.RequestException:
            target.last_status = 0  # 0 = connection error
        target.last_checked = datetime.now(timezone.utc)
        db.session.commit()


def schedule_target(target):
    job_id = f"ping_{target.id}"
    scheduler.add_job(
        ping_url,
        "interval",
        seconds=target.interval_seconds,
        id=job_id,
        args=[target.id],
        replace_existing=True,
        next_run_time=datetime.now(timezone.utc) + timedelta(seconds=3),
    )


# Re-schedule all existing targets on startup
with app.app_context():
    for t in Target.query.all():
        schedule_target(t)

scheduler.start()


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/targets")
def list_targets():
    targets = Target.query.order_by(Target.created_at.desc()).all()
    return jsonify(
        [
            {
                "id": t.id,
                "url": t.url,
                "interval_seconds": t.interval_seconds,
                "last_status": t.last_status,
                "last_checked": t.last_checked.isoformat()
                if t.last_checked
                else None,
            }
            for t in targets
        ]
    )


@app.route("/api/targets", methods=["POST"])
def add_target():
    data = request.get_json()
    url = data.get("url", "").strip()
    if not url:
        return jsonify({"error": "URL is required"}), 400

    existing = Target.query.filter_by(url=url).first()
    if existing:
        return jsonify({"error": "URL already exists"}), 409

    target = Target(url=url, interval_seconds=data.get("interval_seconds", 300))
    db.session.add(target)
    db.session.commit()

    schedule_target(target)

    return jsonify({"id": target.id, "url": target.url}), 201


@app.route("/api/targets/<int:target_id>", methods=["DELETE"])
def remove_target(target_id):
    target = db.session.get(Target, target_id)
    if not target:
        return jsonify({"error": "Not found"}), 404

    job_id = f"ping_{target.id}"
    if scheduler.get_job(job_id):
        scheduler.remove_job(job_id)

    db.session.delete(target)
    db.session.commit()
    return "", 204


@app.route("/health")
def health():
    return "ok", 200


@app.route("/health/sometimes-down")
def health_sometimes_down():
    import random
    return ("ok", 200) if random.random() > 0.3 else ("fail", 500)


if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
