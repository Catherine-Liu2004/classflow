"""Run a reproducible local HTTP load check for #26 (NFR-01/NFR-02).

The script starts one Uvicorn process with an isolated temporary SQLite database,
creates 50 synthetic student accounts, and runs a 60-second closed-loop mixed
read/write workload. It is a local verification tool, not a production capacity
claim. Results depend on the machine and workload described in the output.
"""
import argparse
import concurrent.futures
import hashlib
import json
import math
import os
import platform
import random
import secrets
import socket
import sqlite3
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


def percentile(values, p):
    """Nearest-rank percentile: the smallest value covering at least p of samples."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100.0 * len(ordered)))
    return ordered[rank - 1]


def summary(records):
    latencies = [item["latency_ms"] for item in records]
    if not latencies:
        return {"requests": 0}
    return {
        "requests": len(records),
        "ok": sum(1 for item in records if 200 <= item["status"] < 300),
        "failed": sum(1 for item in records if not 200 <= item["status"] < 300),
        "mean_ms": round(sum(latencies) / len(latencies), 2),
        "p50_ms": round(percentile(latencies, 50), 2),
        "p95_ms": round(percentile(latencies, 95), 2),
        "p99_ms": round(percentile(latencies, 99), 2),
        "max_ms": round(max(latencies), 2),
    }


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def seed_students(db_path, count):
    """Synthetic accounts only; same scheme as the application's demo accounts."""
    import src.app as app_module

    db = sqlite3.connect(db_path)
    for index in range(1, count + 1):
        name = f"bench_student_{index:02d}"
        salt = secrets.token_hex(8)
        password = app_module.password_hash("bench-pass", salt)
        db.execute(
            "INSERT OR IGNORE INTO users(name,salt,password,role) VALUES (?,?,?,?)",
            (name, salt, password, "student"),
        )
    db.commit()
    db.close()


def login(client, username, password):
    response = client.post("/api/v1/login", json={"username": username, "password": password})
    response.raise_for_status()
    return response.json()["token"]


def wait_for_health(base_url, process, log_path):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"uvicorn exited early; see {log_path}")
        try:
            if httpx.get(base_url + "/health", timeout=1).status_code == 200:
                return
        except httpx.HTTPError:
            time.sleep(0.1)
    raise RuntimeError(f"uvicorn did not become healthy; see {log_path}")


def run(args):
    import src.app as app_module

    duration = args.duration
    users = args.users
    seed = args.seed
    with tempfile.TemporaryDirectory(prefix="classflow-bench-") as tmp:
        db_path = str(Path(tmp) / "benchmark.db")
        port = args.port or free_port()
        base_url = f"http://127.0.0.1:{port}"
        log_path = Path(tmp) / "uvicorn.log"
        env = os.environ.copy()
        env["CLASSFLOW_DB"] = db_path
        env["CLASSFLOW_DB_TIMEOUT"] = "15"
        log_handle = open(log_path, "wb")
        process = subprocess.Popen(
            [
                sys.executable, "-m", "uvicorn", "src.app:app",
                "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning",
            ],
            cwd=str(ROOT),
            env=env,
            stdout=log_handle,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_for_health(base_url, process, log_path)
            seed_students(db_path, users)
            with httpx.Client(base_url=base_url, timeout=20) as setup:
                teacher = login(setup, "teacher", "teacher-demo")
                teacher_headers = {"Authorization": "Bearer " + teacher}
                course = setup.post(
                    "/api/v1/courses", json={"name": "Load test"}, headers=teacher_headers
                ).json()["id"]
                task_ids = []
                for number in range(1, 4):
                    task_ids.append(
                        setup.post(
                            f"/api/v1/courses/{course}/tasks",
                            json={"title": f"Load task {number}"},
                            headers=teacher_headers,
                        ).json()["id"]
                    )
                tokens = []
                for index in range(1, users + 1):
                    token = login(setup, f"bench_student_{index:02d}", "bench-pass")
                    tokens.append(token)
                    joined = setup.post(
                        f"/api/v1/courses/{course}/join",
                        json={},
                        headers={"Authorization": "Bearer " + token},
                    )
                    joined.raise_for_status()

                # Warm caches and SQLite pages; these samples are not measured.
                for index, token in enumerate(tokens[: min(10, users)]):
                    headers = {"Authorization": "Bearer " + token}
                    setup.get("/api/v1/student/tasks", headers=headers)
                    setup.get(
                        f"/api/v1/tasks/{task_ids[index % len(task_ids)]}/submissions",
                        headers=headers,
                    )

            barrier = threading.Barrier(users + 1)
            start_at = {"value": 0.0}
            all_records = []
            records_lock = threading.Lock()

            def student_worker(index, token):
                headers = {"Authorization": "Bearer " + token}
                rng = random.Random(seed + index)
                local_records = []
                sequence = 0
                timeout = httpx.Timeout(20.0)
                limits = httpx.Limits(max_connections=4, max_keepalive_connections=2)
                with httpx.Client(base_url=base_url, headers=headers, timeout=timeout, limits=limits) as client:
                    barrier.wait(timeout=20)
                    deadline = start_at["value"] + duration
                    while time.perf_counter() < deadline:
                        choice = rng.random()
                        task_id = task_ids[rng.randrange(len(task_ids))]
                        if choice < 0.30:
                            operation = "student_tasks"
                            method, path, body = "GET", "/api/v1/student/tasks", None
                        elif choice < 0.48:
                            operation = "course_tasks"
                            method, path, body = "GET", f"/api/v1/courses/{course}/tasks", None
                        elif choice < 0.70:
                            operation = "history"
                            method, path, body = "GET", f"/api/v1/tasks/{task_id}/submissions", None
                        elif choice < 0.80:
                            operation = "student_feedback"
                            method, path, body = "GET", "/api/v1/student/feedback", None
                        else:
                            operation = "submit"
                            method, path = "POST", f"/api/v1/tasks/{task_id}/submissions"
                            sequence += 1
                            body = {
                                "answer": f"load answer from worker {index}, sequence {sequence}",
                                "idempotency_key": f"bench-{index}-{sequence}",
                            }
                        started = time.perf_counter()
                        try:
                            response = client.request(method, path, json=body)
                            status = response.status_code
                        except Exception:
                            status = 0
                        elapsed_ms = (time.perf_counter() - started) * 1000
                        local_records.append(
                            {
                                "op": operation,
                                "status": status,
                                "latency_ms": elapsed_ms,
                                "at": time.perf_counter(),
                            }
                        )
                        # Closed-loop think time models students reading/thinking between actions.
                        time.sleep(rng.uniform(args.think_min, args.think_max))
                with records_lock:
                    all_records.extend(local_records)

            with concurrent.futures.ThreadPoolExecutor(max_workers=users) as pool:
                futures = [
                    pool.submit(student_worker, index, tokens[index - 1])
                    for index in range(1, users + 1)
                ]
                start_at["value"] = time.perf_counter()
                barrier.wait(timeout=20)
                for future in futures:
                    future.result()
            finish_at = time.perf_counter()
            # Stop the server so SQLite/WAL handles are released before cleanup.
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
            log_handle.close()

            overall = summary(all_records)
            per_operation = {}
            for operation in sorted({item["op"] for item in all_records}):
                per_operation[operation] = summary(
                    [item for item in all_records if item["op"] == operation]
                )
            db = sqlite3.connect(db_path)
            persisted = db.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
            unique_attempts = db.execute(
                "SELECT COUNT(*), COUNT(DISTINCT task_id || ':' || student_id || ':' || attempt) FROM submissions"
            ).fetchone()
            db.close()
            successful_submits = per_operation.get("submit", {}).get("ok", 0)
            if overall["failed"]:
                status_counts = {}
                for item in all_records:
                    status_counts[str(item["status"])] = status_counts.get(str(item["status"]), 0) + 1
                print("non-success HTTP statuses:", status_counts, file=sys.stderr)
            report = {
                "issue": "#26 (NFR-01/NFR-02)",
                "date": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "environment": {
                    "platform": platform.platform(),
                    "processor": platform.processor(),
                    "logical_cpus": os.cpu_count(),
                    "python": platform.python_version(),
                    "sqlite": sqlite3.sqlite_version,
                    "fastapi": __import__("fastapi").__version__,
                    "uvicorn": __import__("uvicorn").__version__,
                    "httpx": httpx.__version__,
                    "server_workers": 1,
                    "database": "SQLite WAL (isolated temporary database)",
                },
                "workload": {
                    "simulated_students": users,
                    "duration_seconds": round(duration, 2),
                    "actual_seconds": round(finish_at - start_at["value"], 2),
                    "think_time_seconds": [args.think_min, args.think_max],
                    "mix_weights": {
                        "student_tasks": 30,
                        "course_tasks": 18,
                        "history": 22,
                        "student_feedback": 10,
                        "submit": 20,
                    },
                    "seed": seed,
                    "percentile_method": "nearest-rank",
                    "target_p95_ms": 800,
                },
                "overall": overall,
                "throughput_requests_per_second": round(overall["requests"] / (finish_at - start_at["value"]), 2),
                "per_operation": per_operation,
                "persistence": {
                    "successful_submit_responses": successful_submits,
                    "persisted_submission_rows": persisted,
                    "distinct_student_task_attempt_keys": unique_attempts[1],
                    "all_wal_rows_have_unique_attempt": unique_attempts[0] == unique_attempts[1],
                    "matches": persisted == successful_submits,
                },
            }
            report["passed_local_targets"] = {
                "p95_at_most_800ms": overall.get("p95_ms") is not None and overall["p95_ms"] <= 800,
                "no_failed_requests": overall.get("failed", 1) == 0,
                "all_successful_submits_persisted": persisted == successful_submits,
            }
            if args.report:
                report_path = Path(args.report)
                report_path.parent.mkdir(parents=True, exist_ok=True)
                report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
    parser.add_argument("--duration", type=float, default=60.0, help="measured load duration in seconds")
    parser.add_argument("--users", type=int, default=50, help="concurrent synthetic students")
    parser.add_argument("--think-min", type=float, default=0.25, help="minimum think time per request")
    parser.add_argument("--think-max", type=float, default=0.75, help="maximum think time per request")
    parser.add_argument("--seed", type=int, default=20261231)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--report", help="optional path to write the full JSON report")
    raise SystemExit(run(parser.parse_args()))
