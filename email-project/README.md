# SJSU Professor Outreach Mailer

Sends an individually personalized TA/ISA/RA inquiry email to each professor in
`data/professors.csv`, with your resume attached, from your SJSU Gmail account.
Every email is sent separately (no BCC), throttled, logged, and resumable.
No dependencies — Python 3 stdlib only. No AI API calls at runtime: the
personalization lives in the `personalized_hook` column of the CSV.

## Files

| File | Purpose |
|---|---|
| `data/professors.csv` | The dataset: 49 tenure-line professors (CS, Computer Engineering, Applied Data Science) with research areas and pre-written personalized hooks, plus 34 CS lecturers (excluded by default, `include=no`) |
| `template.txt` | The email. First line is the subject. `{salutation}` and `{personalized_hook}` (any CSV column works) are filled per professor |
| `send_emails.py` | The sender |
| `assets/Siddharth_Resume.pdf` | Attached to every email |
| `sent_log.csv` | Created at runtime — records every successful send so reruns never double-email anyone |
| `outbox_preview/` | Created by `--dry-run` — one rendered email per professor for review |

## One-time setup

1. Your SJSU account is Google Workspace. Enable 2-Step Verification on it, then
   create an **App Password**: <https://myaccount.google.com/apppasswords>
   (if that page says app passwords aren't available, SJSU's admin has disabled
   them — tell Claude and we'll switch the script to the Gmail API instead).
2. Create a `.env` file in this folder (never commit it):

   ```
   SJSU_EMAIL=siddharthpawar.jetling@sjsu.edu
   SJSU_APP_PASSWORD=xxxxxxxxxxxxxxxx
   ```

## Workflow

```bash
# 1. Review the emails — renders everything, sends nothing
python3 send_emails.py --dry-run
open outbox_preview/

# 2. Prune the list: in data/professors.csv set include=no for anyone you
#    don't want to contact, and edit any hook you want to tweak.

# 3. Send yourself one real email (with attachment) to see how it lands
python3 send_emails.py --test siddharthpawar.jetling@sjsu.edu

# 4. Send for real. Throttled 45–90s between emails; ~50/day is a sane cap.
python3 send_emails.py --limit 25
# rerun tomorrow — sent_log.csv makes it resume where it left off
```

## Safety rails

- Asks for explicit confirmation before real sends.
- Skips any row whose `personalized_hook` is empty or `TODO`.
- Randomized 45–90 s delay between sends (a burst looks like a compromised account).
- Stops on the first send error; already-sent addresses are logged, so rerunning is safe.

## Data notes

- Scraped from sjsu.edu department pages (CS, CMPE, Applied Data Science), July 2026.
- Two emails are pattern-derived and unverified: **Bernardo Flores** and
  **Mohammad Masum** (their profile pages don't display an address). Worst case
  the send bounces — harmless.
- Lecturers have no research areas/hooks; if you want to contact them about
  TA/ISA roles, write a generic-but-warm hook and flip `include` to `yes`.
