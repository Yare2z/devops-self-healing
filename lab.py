"""Действия Jenkins. При демонстрации восстановление выполняет только heal07."""
import argparse
import json
import subprocess
import time
from pathlib import Path

import monitor as m

IMAGE = "stock07:lab"
OUT = Path("evidence")
MODES = ("SETUP", "CHECK", "STOP", "HANG", "LIMIT", "REPAIR")


def require(ok, text):
    if not ok:
        raise RuntimeError(text)


def events():
    return m.LOG.read_text() if m.LOG.exists() else ""


def setup():
    image = m.docker("image", "inspect", "-f", "{{.Id}}", IMAGE)
    names = m.docker("ps", "-a", "--format", "{{.Names}}").splitlines()
    if m.NAME not in names:
        print("CREATE", m.NAME, image)
        m.docker("run", "-d", "--name", m.NAME, "--label", m.LABEL + "=stock",
                 "--restart=no", "--read-only", "--cap-drop=ALL",
                 "--security-opt=no-new-privileges", "--pids-limit=64", "--memory=128m",
                 "-p", f"127.0.0.1:{m.PORT}:8080",
                 "--mount", f"type=bind,src={m.FAULT.parent},dst=/control,readonly", image)
    else:
        require(m.target()["Image"] == image, "Image differs. Inspect the old version first.")
        print("REUSE", m.NAME, "same image, no restart")
    m.target()
    m.ENABLED.touch(exist_ok=True)


def healthy():
    return (m.STATE.exists() and m.load().phase == "HEALTHY"
            and m.probe()[0] and m.probe("/stock")[0])


def wait_for(predicate, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(1)
    raise RuntimeError(f"Condition not met in {seconds}s, check incidents.log")


def snapshot():
    data = m.target()
    result = {"id": data["Id"][:12], "started": data["State"]["StartedAt"],
              "running": data["State"]["Running"], "state": m.load().phase,
              "attempts": m.load().attempts, "health": m.probe()[1], "stock": m.probe("/stock")[1]}
    print(json.dumps(result))
    return result


def demonstrate(mode, before, offset):
    require(healthy() and not m.FAULT.exists(), "Demo requires healthy baseline. Try REPAIR.")
    target = m.target()["Id"]
    print("INJECT", mode, "target", target[:12])
    if mode == "STOP":
        m.docker("stop", "-t", "2", target)
        require(not m.target()["State"]["Running"], "Stop was not observed")
    elif mode == "HANG":
        m.docker("kill", "--signal=USR1", target)
    else:
        m.FAULT.touch()
    ok, detail = m.probe()
    print("AFTER INJECTION", detail, "running =", m.target()["State"]["Running"])
    require(not ok, "The service still responds")
    if mode == "LIMIT":
        wait_for(lambda: m.load().phase == "BLOCKED", 80)
        blocked = snapshot()
        time.sleep(10)  # Проверка ещё нескольких циклов после блокировки.
        require(snapshot() == blocked and m.load().attempts == m.LIMIT, "Limit not stable")
        lines = events()[offset:]
        require(lines.count(" ATTEMPT ") == m.LIMIT and " LIMIT " in lines, "Wrong attempt count")
        print("LIMIT VERIFIED. Service remains unavailable. Run REPAIR.")
        return 2
    wait_for(lambda: " RECOVERED " in events()[offset:] and healthy(), 65)
    after = snapshot()
    action = "start" if mode == "STOP" else "restart"
    lines = events()[offset:]
    require(" OPEN " in lines and f" {action} " in lines, "Missing incident or action")
    require(before["id"] == after["id"] and before["started"] != after["started"],
            "Expected the same container with a new start time")
    return 0


def run(mode, offset):
    subprocess.run(["systemctl", "is-active", "--quiet", "heal07"], check=True)
    require(Path("monitor.py").read_bytes() == Path("/opt/heal07/monitor.py").read_bytes(),
            "Run sudo bash install.sh from this revision")
    if mode == "SETUP":
        setup()
    require(m.ENABLED.exists(), "Run SETUP first")
    if mode == "REPAIR":
        m.target()
        m.FAULT.unlink(missing_ok=True)
        print("Fault marker removed. Waiting for two successful probes if incident is open.")
    if mode in ("SETUP", "REPAIR"):
        wait_for(healthy, 45)
    before = snapshot()
    if mode in ("STOP", "HANG", "LIMIT"):
        return demonstrate(mode, before, offset)
    require(healthy(), "Health or business response failed")
    if mode == "CHECK":
        time.sleep(7)
        require(snapshot() == before and healthy(), "Baseline changed")
    print("PASS", mode)
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=MODES)
    mode = parser.parse_args().mode
    OUT.mkdir(exist_ok=True)
    offset = len(events())
    start = time.monotonic()
    try:
        return run(mode, offset)
    finally:
        delta = events()[offset:]
        print(delta or "No incident events during this run")
        (OUT / "incidents.log").write_text(delta)
        if m.STATE.exists():
            (OUT / "state.json").write_text(m.STATE.read_text())
        print(f"Elapsed: {time.monotonic() - start:.1f} s")


if __name__ == "__main__":
    raise SystemExit(main())
