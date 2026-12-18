"""Read public archive receipts. Only the workflow's separate dispatch job can start a run."""
import datetime as dt
import json
import os
import subprocess
import time
from zoneinfo import ZoneInfo

BJ = ZoneInfo("Asia/Shanghai")
DC30 = "repos/njedu2023-prog/DC30"
SOURCE = "repos/njedu2023-prog/a-share-top3-data"
ARCHIVE = "data/dc30_exit_archive"


def api(path):
    data = subprocess.check_output(["gh", "api", "-H", "Accept: application/vnd.github.raw+json", path],
                                   timeout=30)
    return json.loads(data)


def prior_calendar_closed(latest, d, read):
    last = latest.get("D")
    if not last or not last < d:
        return False
    path = f"{SOURCE}/contents/{ARCHIVE}/calendar/{last}.json?ref=dc30-minute-archive"
    old = read(path)
    return (old.get("D") == last and old.get("exchange") == "SSE"
            and old.get("provider") == "trade_cal"
            and any(r["cal_date"] == d and str(r["is_open"]) == "0" for r in old["days"]))


def archive_ready(d, read=api):
    sha = read(SOURCE + "/git/ref/heads/dc30-minute-archive")["object"]["sha"]
    root = SOURCE + "/contents/" + ARCHIVE
    pool = read(f"{root}/pools/{d}.json?ref={sha}")
    cal = read(f"{root}/calendar/{d}.json?ref={sha}")
    if not (pool.get("complete") is True and pool.get("unresolved") == []
            and pool.get("timing") == "PRE_ENTRY" and cal.get("exchange") == "SSE"
            and cal.get("provider") == "trade_cal"):
        return False
    sessions = [r["cal_date"] for r in cal["days"] if str(r["is_open"]) == "1"]
    if sessions != [d, cal["T"], cal["U"]] or sessions != [pool[k] for k in "DTU"] or cal["D"] != d:
        return False
    stamp = dt.datetime.fromisoformat(pool["captured_at"])
    return bool(stamp.tzinfo and stamp.astimezone(BJ).strftime("%Y%m%d%H%M") >= d + "1850")


def delivered(latest, d):
    return (latest.get("D") == d and latest.get("forward") is True
            and latest.get("status") in ("READY", "EMPTY"))


def watch(check, clock, sleep, read=api):
    now = clock()
    latest_url = DC30 + "/contents/docs/data/latest.json?ref=main"
    if check:
        latest = read(latest_url)
        d = latest["D"]
        if not delivered(latest, d) or not archive_ready(d, read):
            raise ValueError("No current verified delivery to check")
        return d
    d = now.strftime("%Y%m%d")
    if now.weekday() >= 5 or not dt.time(18, 45) <= now.time() < dt.time(20, 10):
        return None
    deadline = now.replace(hour=20, minute=10, second=0, microsecond=0)
    due = now.replace(hour=19, minute=30, second=0, microsecond=0)
    if now < due:
        sleep((due - now).total_seconds())
    while clock() < deadline:
        try:
            latest = read(latest_url)
            if delivered(latest, d):
                print(d, "already frozen; full receipt checked by cascade")
                return None
            if prior_calendar_closed(latest, d, read):
                print(d, "SSE closed")
                return None
            if archive_ready(d, read):
                runs = read(DC30 + "/actions/workflows/cascade.yml/runs?branch=main&per_page=10")
                active = any(r["status"] != "completed" for r in runs["workflow_runs"])
                if not active and due <= clock() < deadline:
                    return d
                print(d, "cascade already active")
        except (subprocess.SubprocessError, ValueError, KeyError) as exc:
            print(d, "waiting for a readable, dated archive:", type(exc).__name__)
        if clock() < deadline:
            sleep(min(300, max(1, (deadline - clock()).total_seconds())))
    print("::warning::No new dispatch by 20:10; leave final reconciliation to the monitor")
    return None


if __name__ == "__main__":
    result = watch(os.environ["GITHUB_EVENT_NAME"] != "schedule", lambda: dt.datetime.now(BJ), time.sleep)
    if result:
        dt.datetime.strptime(result, "%Y%m%d")
        print("D", result)
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            print("date=" + result, file=f)
