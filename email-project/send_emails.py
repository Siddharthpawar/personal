#!/usr/bin/env python3
"""
Personalized TA/ISA/RA outreach mailer for SJSU professors.

Reads data/professors.csv, renders template.txt per professor, attaches the
resume PDF, and sends each email individually from your SJSU Gmail account
via SMTP (app password required). Stdlib only — no dependencies.

Usage:
  python3 send_emails.py --dry-run              # render all emails to outbox_preview/, send nothing
  python3 send_emails.py --test you@sjsu.edu    # send ONE sample email to yourself
  python3 send_emails.py                        # send for real (throttled, resumable)
  python3 send_emails.py --limit 25             # cap sends for this run

Credentials come from environment variables or a .env file next to this script:
  SJSU_EMAIL=you@sjsu.edu
  SJSU_APP_PASSWORD=xxxxxxxxxxxxxxxx   (Google App Password, not your real password)
"""

import argparse
import csv
import os
import random
import re
import smtplib
import ssl
import sys
import time
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CSV_PATH = ROOT / "data" / "professors.csv"
TEMPLATE_PATH = ROOT / "template.txt"
RESUME_PATH = ROOT / "assets" / "Siddharth_Resume.pdf"
SENT_LOG = ROOT / "sent_log.csv"
PREVIEW_DIR = ROOT / "outbox_preview"

SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465

DELAY_MIN_S = 10
DELAY_MAX_S = 20


def load_env():
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def load_template():
    text = TEMPLATE_PATH.read_text()
    m = re.match(r"Subject:\s*(.+)\n\n", text)
    if not m:
        sys.exit("template.txt must start with 'Subject: ...' followed by a blank line")
    return m.group(1).strip(), text[m.end():]


def load_recipients():
    with open(CSV_PATH, newline="") as f:
        rows = list(csv.DictReader(f))
    ok, skipped = [], []
    for r in rows:
        if r["include"].strip().lower() != "yes":
            continue
        hook = r["personalized_hook"].strip()
        if not hook or hook.upper().startswith("TODO"):
            skipped.append((r["name"], "missing personalized_hook"))
            continue
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", r["email"].strip()):
            skipped.append((r["name"], f"bad email: {r['email']}"))
            continue
        ok.append(r)
    return ok, skipped


def load_sent():
    if not SENT_LOG.exists():
        return set()
    with open(SENT_LOG, newline="") as f:
        return {row["email"] for row in csv.DictReader(f)}


def log_sent(row):
    new = not SENT_LOG.exists()
    with open(SENT_LOG, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["email", "name", "sent_at"])
        w.writerow([row["email"], row["name"], datetime.now().isoformat(timespec="seconds")])


def render(subject_tpl, body_tpl, row):
    slots = {k: v.strip() for k, v in row.items()}
    try:
        return subject_tpl.format(**slots), body_tpl.format(**slots)
    except KeyError as e:
        sys.exit(f"template references unknown column {e} — available: {', '.join(slots)}")


def build_message(sender, row, subject, body, resume_bytes):
    msg = EmailMessage()
    msg["From"] = f"Siddharth Jetling <{sender}>"
    msg["To"] = row["email"]
    msg["Subject"] = subject
    msg.set_content(body)
    msg.add_attachment(resume_bytes, maintype="application", subtype="pdf",
                       filename="Siddharth_Jetling_Resume.pdf")
    return msg


def send_one(sender, password, msg):
    ctx = ssl.create_default_context()
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx) as smtp:
        smtp.login(sender, password)
        smtp.send_message(msg)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="render emails to outbox_preview/ without sending")
    ap.add_argument("--test", metavar="EMAIL", help="send one sample email (first recipient's content) to this address")
    ap.add_argument("--limit", type=int, default=0, help="max emails to send this run (0 = no cap)")
    ap.add_argument("--delay-min", type=float, default=DELAY_MIN_S, help=f"min seconds between sends (default {DELAY_MIN_S})")
    ap.add_argument("--delay-max", type=float, default=DELAY_MAX_S, help=f"max seconds between sends (default {DELAY_MAX_S})")
    args = ap.parse_args()

    load_env()
    subject_tpl, body_tpl = load_template()
    if not RESUME_PATH.exists():
        sys.exit(f"resume not found at {RESUME_PATH}")
    resume_bytes = RESUME_PATH.read_bytes()

    recipients, skipped = load_recipients()
    for name, why in skipped:
        print(f"  ! skipping {name}: {why}")
    sent_before = load_sent()
    todo = [r for r in recipients if r["email"] not in sent_before]
    print(f"{len(recipients)} included, {len(sent_before)} already sent, {len(todo)} to go")

    if args.dry_run:
        PREVIEW_DIR.mkdir(exist_ok=True)
        for row in todo:
            subject, body = render(subject_tpl, body_tpl, row)
            out = PREVIEW_DIR / f"{row['email'].split('@')[0]}.txt"
            out.write_text(f"To: {row['email']}\nSubject: {subject}\nAttachment: Siddharth_Jetling_Resume.pdf\n\n{body}")
        print(f"dry run: wrote {len(todo)} previews to {PREVIEW_DIR}/ — nothing sent")
        return

    sender = os.environ.get("SJSU_EMAIL")
    password = os.environ.get("SJSU_APP_PASSWORD")
    if not sender or not password:
        sys.exit("set SJSU_EMAIL and SJSU_APP_PASSWORD (env vars or .env file)")

    if args.test:
        row = dict(todo[0] if todo else recipients[0])
        subject, body = render(subject_tpl, body_tpl, row)
        msg = build_message(sender, {**row, "email": args.test}, f"[TEST] {subject}", body, resume_bytes)
        send_one(sender, password, msg)
        print(f"test email (content for {row['name']}) sent to {args.test}")
        return

    if not todo:
        print("nothing to send")
        return

    confirm = input(f"About to send {len(todo)} individual emails from {sender}. Type 'send' to proceed: ")
    if confirm.strip().lower() != "send":
        print("aborted")
        return

    count = 0
    for row in todo:
        if args.limit and count >= args.limit:
            print(f"reached --limit {args.limit}, stopping")
            break
        subject, body = render(subject_tpl, body_tpl, row)
        msg = build_message(sender, row, subject, body, resume_bytes)
        try:
            send_one(sender, password, msg)
        except smtplib.SMTPAuthenticationError:
            sys.exit("authentication failed — check SJSU_EMAIL / SJSU_APP_PASSWORD")
        except Exception as e:
            print(f"  ✗ {row['email']}: {e} — stopping (already-sent emails are logged; rerun to resume)")
            break
        log_sent(row)
        count += 1
        print(f"  ✓ [{count}/{len(todo)}] {row['name']} <{row['email']}>")
        if count < len(todo) and (not args.limit or count < args.limit):
            pause = random.uniform(args.delay_min, args.delay_max)
            time.sleep(pause)
    print(f"done: {count} sent this run, {len(sent_before) + count} total")


if __name__ == "__main__":
    main()
