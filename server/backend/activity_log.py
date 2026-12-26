"""Write structured activity records without exposing request payloads."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import threading

from .common import SERVER

_lock = threading.Lock()


def write_log(record):
    path = Path(os.environ.get("QUIZZHUB_LOG_PATH") or SERVER / "logs" / "server.log")
    entry = {"timestamp": datetime.now(timezone.utc).isoformat(), **record}
    line = json.dumps(entry, ensure_ascii=False)
    try:
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
    except OSError:
        print(line, file=sys.stderr)


def log_system_error(component, error):
    write_log({"action": "SYSTEM_ERROR", "detail": {
        "component": component, "error_type": type(error).__name__,
    }})
