#!/usr/bin/env python3
"""Tự sửa container mất mạng vì agent bị tạo lại, chạy mỗi phút bởi pa-heal.timer.

llm-proxy và mcp dùng chung network namespace với agent (`network_mode: service:agent`). Tạo lại
riêng agent (`./dc up -d agent`, `./dc up -d agent mcp`…) thì chúng vẫn bám namespace của container
agent cũ đã chết: Hermes gọi 127.0.0.1:8080 bị "Connection refused", mọi lượt chat `run.failed`
(19/11: im lặng gần 9 tiếng). Vòng tự sửa trong start.sh chỉ sống khi terminal start.sh còn mở.

Mỗi lần chạy: agent đang chạy và có container (restart != no) trỏ `container:<id>` khác id agent
hiện tại → `<thư mục đã bật stack>/dc up -d --no-deps --force-recreate <các service đó>`.
Không bật lại gì khi agent đang tắt (người dùng `down`/Ctrl+C) và bỏ qua khi start.sh đang giữ
khoá (nó tự giám sát, hoặc đang `down`). Chỉ dùng stdlib.

    python3 infra/pa-heal.py            # như timer
    journalctl --user -u pa-heal        # log
"""
import fcntl
import json
import pathlib
import subprocess
import sys

PROJECT = "personal-assistant"
LOCK = pathlib.Path.home() / ".config/personal-assistant/start.lock"
SERVICE = "com.docker.compose.service"
WORKDIR = "com.docker.compose.project.working_dir"


def stale_services(agent, others):
    """Service (sắp xếp) đang bám namespace của một container agent không còn là `agent`."""
    out = []
    for c in others:
        host = c["HostConfig"]
        mode = host.get("NetworkMode", "")
        if not mode.startswith("container:") or mode.split(":", 1)[1] == agent["Id"]:
            continue
        # Container chạy một lần (llm-warmup, restart "no") đã thoát: không cần bật lại.
        if (host.get("RestartPolicy") or {}).get("Name", "") in ("", "no"):
            continue
        out.append(c["Config"]["Labels"][SERVICE])
    return sorted(out)


def inspect_project():
    ids = subprocess.run(["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={PROJECT}"],
                         check=True, capture_output=True, text=True).stdout.split()
    if not ids:
        return []
    return json.loads(subprocess.run(["docker", "inspect", *ids], check=True, capture_output=True,
                                     text=True).stdout)


def main():
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0  # start.sh đang chạy (tự giám sát) hoặc đang dọn dẹp
        containers = inspect_project()
        agents = [c for c in containers if c["Config"]["Labels"].get(SERVICE) == "agent"]
        if len(agents) != 1 or not agents[0]["State"].get("Running"):
            return 0
        agent = agents[0]
        stale = stale_services(agent, [c for c in containers if c is not agent])
        if not stale:
            return 0
        dc = pathlib.Path(agent["Config"]["Labels"][WORKDIR]) / "dc"
        print(f"{', '.join(stale)} bám network namespace của agent cũ — tạo lại", flush=True)
        r = subprocess.run([str(dc), "up", "-d", "--no-deps", "--force-recreate", *stale])
        if r.returncode:
            print(f"tạo lại lỗi (mã {r.returncode}) — xem: {dc} logs {' '.join(stale)}", file=sys.stderr)
        return r.returncode


if __name__ == "__main__":
    sys.exit(main())
