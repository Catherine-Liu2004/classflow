"""Measure NFR-03 locally with 50 real WebSocket connections and one submission."""
import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.benchmark_classroom import free_port, login, wait_for_health  # noqa: E402


def percentile(values, p):
    ordered = sorted(values)
    return ordered[max(1, __import__("math").ceil(p / 100 * len(ordered))) - 1]


def run(args):
    from websockets.sync.client import connect

    with tempfile.TemporaryDirectory(prefix="classflow-ws-") as tmp:
        db_path = str(Path(tmp) / "websocket.db")
        port = args.port or free_port()
        base_url = f"http://127.0.0.1:{port}"
        ws_base = f"ws://127.0.0.1:{port}"
        log_path = Path(tmp) / "uvicorn.log"
        env = os.environ.copy()
        env["CLASSFLOW_DB"] = db_path
        log_handle = open(log_path, "wb")
        process = subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn", "src.app:app",
                "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning",
            ],
            cwd=str(ROOT), env=env, stdout=log_handle, stderr=subprocess.STDOUT,
        )
        try:
            wait_for_health(base_url, process, log_path)
            with httpx.Client(base_url=base_url, timeout=20) as client:
                teacher = login(client, "teacher", "teacher-demo")
                student = login(client, "student", "student-demo")
                teacher_headers = {"Authorization": "Bearer " + teacher}
                student_headers = {"Authorization": "Bearer " + student}
                course = client.post(
                    "/api/v1/courses", json={"name": "WS latency"}, headers=teacher_headers
                ).json()["id"]
                task = client.post(
                    f"/api/v1/courses/{course}/tasks",
                    json={"title": "WS push"},
                    headers=teacher_headers,
                ).json()["id"]
                client.post(
                    f"/api/v1/courses/{course}/join", json={}, headers=student_headers
                ).raise_for_status()

            count = args.clients
            url = f"{ws_base}/api/v1/ws/tasks/{task}/progress?token={teacher}"
            ready = threading.Event()
            lock = threading.Lock()
            state = {"ready": 0, "finished": {}, "errors": []}

            def listener(index):
                try:
                    with connect(url, open_timeout=15, close_timeout=3) as socket:
                        initial = json.loads(socket.recv(timeout=15))
                        if initial.get("type") != "progress":
                            raise AssertionError("missing initial progress snapshot")
                        with lock:
                            state["ready"] += 1
                            if state["ready"] == count:
                                ready.set()
                        while True:
                            message = json.loads(socket.recv(timeout=10))
                            if (
                                message.get("type") == "progress"
                                and message["data"].get("submitted") == 1
                            ):
                                with lock:
                                    state["finished"][index] = time.perf_counter()
                                return
                except Exception as exc:  # report failures explicitly in the result
                    with lock:
                        state["errors"].append(f"listener {index}: {type(exc).__name__}: {exc}")
                    with lock:
                        state["ready"] += 1
                        if state["ready"] == count:
                            ready.set()

            threads = [threading.Thread(target=listener, args=(i,), daemon=True) for i in range(count)]
            for thread in threads:
                thread.start()
            if not ready.wait(timeout=30):
                raise RuntimeError(f"websocket connections did not become ready: {state['errors']}")
            if state["errors"]:
                raise RuntimeError("; ".join(state["errors"]))
            # Let the per-connection snapshot loops settle before causing the measured change.
            time.sleep(0.5)
            started = time.perf_counter()
            with httpx.Client(base_url=base_url, timeout=20) as client:
                submitted = client.post(
                    f"/api/v1/tasks/{task}/submissions",
                    json={"answer": "ws benchmark", "idempotency_key": "ws-benchmark-1"},
                    headers=student_headers,
                )
                submitted.raise_for_status()
            response_at = time.perf_counter()
            for thread in threads:
                thread.join(timeout=10)
            if state["errors"]:
                raise RuntimeError("; ".join(state["errors"]))
            missing = count - len(state["finished"])
            latencies = [
                (state["finished"][i] - started) * 1000
                for i in sorted(state["finished"])
            ]
            from_response = [
                (state["finished"][i] - response_at) * 1000
                for i in sorted(state["finished"])
            ]
            report = {
                "issue": "#26 / NFR-03 (AT-NUC-03)",
                "date": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "environment": {
                    "platform": platform.platform(),
                    "logical_cpus": os.cpu_count(),
                    "python": platform.python_version(),
                    "server_workers": 1,
                    "server_push_poll_interval_ms": 200,
                    "websocket_library": __import__("websockets").__version__,
                },
                "workload": {
                    "websocket_connections": count,
                    "submissions_pushed": 1,
                    "target_ms": 1000,
                },
                "all_connections_received_update": missing == 0,
                "missing_updates": missing,
                "latency_from_request_start_ms": {
                    "min": round(min(latencies), 2),
                    "p50": round(percentile(latencies, 50), 2),
                    "p95": round(percentile(latencies, 95), 2),
                    "max": round(max(latencies), 2),
                },
                "latency_from_submit_response_ms": {
                    "p50": round(percentile(from_response, 50), 2),
                    "p95": round(percentile(from_response, 95), 2),
                    "max": round(max(from_response), 2),
                },
                "http_submit_status": submitted.status_code,
                "passed_local_targets": {
                    "all_50_connections_received": missing == 0 and len(latencies) == count,
                    "p95_at_most_1000ms": missing == 0 and percentile(latencies, 95) <= 1000,
                },
            }
            if args.report:
                Path(args.report).write_text(
                    json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                )
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if all(report["passed_local_targets"].values()) else 1
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
            if not log_handle.closed:
                log_handle.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", type=int, default=50)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--report")
    raise SystemExit(run(parser.parse_args()))
