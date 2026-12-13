"""Единственный процесс, который принимает решение о восстановлении."""
import json
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException
from pathlib import Path

ROOT = Path("/var/lib/heal07")
STATE = ROOT / "state.json"
LOG = ROOT / "incidents.log"
ENABLED = ROOT / "enabled"
FAULT = ROOT / "control" / "unavailable"
NAME = "stock07"
LABEL = "devops.lab07"
PORT = 18087
PERIOD = 3
TIMEOUT = 2
DELAYS = (6, 12, 12)  # Минимальное ожидание после каждой попытки.
LIMIT = len(DELAYS)


def probe(path="/health"):
    conn = HTTPConnection("127.0.0.1", PORT, timeout=TIMEOUT)
    expected = ({"service": NAME, "status": "ok"} if path == "/health"
                else {"item": "SSD", "available": 12})
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        if response.status != 200:
            return False, f"HTTP_{response.status}"
        if json.loads(response.read(4096)) != expected:
            return False, "wrong_payload"
        return True, "HTTP_200"
    except (OSError, HTTPException, ValueError) as exc:
        return False, type(exc).__name__
    finally:
        conn.close()


def docker(*args):
    result = subprocess.run(["docker", *args], text=True, capture_output=True, timeout=15)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:200])
    return result.stdout.strip()


def target():
    data = json.loads(docker("container", "inspect", NAME))[0]
    host = data["HostConfig"]
    bindings = [{"HostIp": "127.0.0.1", "HostPort": str(PORT)}]
    if (data["Name"] != "/" + NAME or
            (data["Config"]["Labels"] or {}).get(LABEL) != "stock" or
            host["PortBindings"].get("8080/tcp") != bindings or
            host["RestartPolicy"]["Name"] != "no"):
        raise RuntimeError("Unexpected container configuration. No action.")
    return data


@dataclass
class State:
    phase: str = "HEALTHY"
    incident: str = "-"
    attempts: int = 0
    confirmed: bool = False
    due: float = 0


def decide(s, ok, now):
    """Изменяет состояние, возвращает название события или пустую строку."""
    if ok:
        if s.phase == "HEALTHY":
            return ""
        if s.phase == "SUSPECT":
            s.phase = "HEALTHY"
            return "TRANSIENT"
        if not s.confirmed:
            s.confirmed = True
            return "CONFIRM"
        return "RECOVERED"
    s.confirmed = False
    if s.phase == "HEALTHY":
        s.phase = "SUSPECT"
        return "SUSPECT"
    if s.phase == "BLOCKED" or now < s.due:
        return ""
    if s.phase == "SUSPECT":
        s.incident = uuid.uuid4().hex[:8]
        s.phase = "RECOVERING"
    if s.attempts >= LIMIT:
        s.phase = "BLOCKED"
        return "LIMIT"
    s.due = now + DELAYS[s.attempts]
    s.attempts += 1
    return "ATTEMPT"


def load():
    return State(**json.loads(STATE.read_text())) if STATE.exists() else State()


def save(s):
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(s)) + "\n")
    tmp.replace(STATE)


def record(s, event, detail):
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = f"{stamp} {s.incident} {event} {s.attempts}/{LIMIT} {detail}"
    with LOG.open("a") as out:
        print(line, file=out)
    print(line, flush=True)


def restore(s):
    try:
        data = target()
        running = data["State"]["Running"]
        action = ["restart", "-t", "2"] if running else ["start"]
        record(s, "ACTION", action[0] + " " + data["Id"][:12])
        docker(*action, data["Id"])
        record(s, "ACCEPTED", "waiting_for_HTTP")
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        record(s, "ERROR", str(exc).replace("\n", " "))


def tick():
    state = load()
    before = asdict(state)
    ok, detail = probe()
    event = decide(state, ok, time.time())
    if event == "RECOVERED":
        record(state, event, detail)
        save(State())
        return
    if before != asdict(state) or not STATE.exists():
        save(state)  # Резервируем попытку на диске до вызова Docker.
    if event:
        if event == "ATTEMPT" and state.attempts == 1:
            record(state, "OPEN", detail)
        record(state, event, detail)
    if event == "ATTEMPT":
        restore(state)


if __name__ == "__main__":
    print(f"Watching {NAME} on 127.0.0.1:{PORT}, every {PERIOD}s, limit={LIMIT}")
    while True:
        if ENABLED.exists():
            tick()
        time.sleep(PERIOD)
