import json, time, os
from datetime import datetime, timezone

QUEUE = r"D:\Projects\electrical-flow-tool\task_queue.json"
LOG = r"D:\Projects\electrical-flow-tool\.queue_events.log"
COOLDOWN = 30

last_mod_time = None
last_event_time = None
seen = {}

while True:
    try:
        mtime = os.path.getmtime(QUEUE) if os.path.exists(QUEUE) else None

        if mtime and mtime != last_mod_time:
            last_mod_time = mtime

            raw = open(QUEUE, encoding="utf-8").read()
            data = json.loads(raw)

            now_utc = datetime.now(timezone.utc).isoformat()

            for t in data.get("tasks", []):
                tid = t["task_id"]
                old = seen.get(tid, "")
                cur = t.get("status", "?")

                if old != cur and (cur == "DONE_SUBMITTED" or cur == "NEEDS_FIX"):
                    cooldown_ok = last_event_time is None or (datetime.now(timezone.utc) - datetime.fromisoformat(last_event_time)).total_seconds() > COOLDOWN
                    if cooldown_ok:
                        with open(LOG, "a", encoding="utf-8") as f:
                            f.write(f"EVENT|{now_utc}|{tid}|{old}|{cur}\n")
                        print(f"[EVENT] {tid}: {old} -> {cur}")
                        last_event_time = now_utc

                seen[tid] = cur

        time.sleep(3)
    except KeyboardInterrupt:
        break
    except Exception as e:
        time.sleep(5)
