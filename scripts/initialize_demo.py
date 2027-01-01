#!/usr/bin/env python3
"""Initialize and verify the independent ClassFlow Mock demo on an empty database."""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def build_parser():
    parser = argparse.ArgumentParser(
        description="Run the complete ClassFlow teaching loop with Mock AI only."
    )
    parser.add_argument(
        "--db",
        help="Path to an empty SQLite test database. Omit to use a fresh temporary database.",
    )
    parser.add_argument(
        "--export-dir",
        help="Directory for exported JSON artifacts. Defaults beside --db or inside the temporary workspace.",
    )
    parser.add_argument("--report", help="Optionally write the JSON report to this file.")
    return parser


def write_report(path: str, report: dict) -> Path:
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def response_error(response) -> object:
    try:
        payload = response.json()
    except ValueError:
        return response.text[:500]
    if isinstance(payload, dict):
        return payload.get("detail", payload)
    return payload


def run_demo(args):
    started = time.monotonic()
    temporary = None
    storage = None
    report = None
    exit_code = 0
    previous_db = None
    previous_export = None
    try:
        if args.db:
            db_path = Path(args.db).resolve()
            db_path.parent.mkdir(parents=True, exist_ok=True)
            export_dir = (
                Path(args.export_dir).resolve()
                if args.export_dir
                else db_path.parent / "classflow-demo-exports"
            )
        else:
            temporary = tempfile.TemporaryDirectory(prefix="classflow-independent-demo-")
            workspace = Path(temporary.name)
            db_path = workspace / "classflow-demo.db"
            export_dir = (
                Path(args.export_dir).resolve()
                if args.export_dir
                else workspace / "exports"
            )

        storage = {
            "database_path": str(db_path),
            "export_dir": str(export_dir),
            "database_retained": bool(args.db),
            "export_artifacts_retained": bool(args.db or args.export_dir),
            "temporary_workspace_removed": temporary is not None,
        }
        from fastapi.testclient import TestClient
        from src import app as demo_app

        previous_db = demo_app.DB
        previous_export = demo_app.EXPORT_DIR
        demo_app.DB = str(db_path)
        demo_app.EXPORT_DIR = str(export_dir)

        with TestClient(demo_app.app) as client:
            login = client.post(
                "/api/v1/login",
                json={"username": "teacher", "password": "teacher-demo"},
            )
            if login.status_code != 200:
                report = {
                    "status": "Failed",
                    "http_status": login.status_code,
                    "error": response_error(login),
                    "source_type": demo_app.DEMO_SOURCE_TYPE,
                    "source_label": demo_app.DEMO_SOURCE_LABEL,
                    "storage": storage,
                }
                exit_code = 1
            else:
                headers = {"Authorization": "Bearer " + login.json()["token"]}
                response = client.post("/api/v1/demo/initialize", headers=headers)
                if response.status_code != 201:
                    report = {
                        "status": "Failed",
                        "http_status": response.status_code,
                        "error": response_error(response),
                        "source_type": demo_app.DEMO_SOURCE_TYPE,
                        "source_label": demo_app.DEMO_SOURCE_LABEL,
                        "storage": storage,
                    }
                    exit_code = 1
                else:
                    report = response.json()
                    export = report.get("export") or {}
                    job_id = export.get("job_id")
                    download = client.get(
                        f"/api/v1/exports/{job_id}/download", headers=headers
                    )
                    errors = ["Export download failed"]
                    if download.status_code == 200:
                        document = download.json()
                        errors = demo_app.export_document_errors(
                            document,
                            expected_job_id=job_id,
                            expected_lesson_id=report["lesson"]["id"],
                            expected_schema_version=export.get("schema_version"),
                        )
                        report["download_verification"] = {
                            "http_status": download.status_code,
                            "job_id": document.get("job_id"),
                            "schema_version": document.get("schema_version"),
                            "schema_valid": not errors,
                            "summary": document.get("summary"),
                            "source_type": document.get("source_type"),
                            "source_label": document.get("source_label"),
                        }
                    if download.status_code != 200 or errors:
                        report.update(
                            {
                                "status": "Failed",
                                "http_status": download.status_code,
                                "error": "Export download verification failed: "
                                + "; ".join(errors[:5]),
                            }
                        )
                        exit_code = 1
                    else:
                        report["verification"] = {
                            "download_verified": True,
                            "export_schema_valid": True,
                            "mock_sources_labeled": True,
                        }
        if report is not None:
            report["script_elapsed_seconds"] = round(time.monotonic() - started, 3)
            report["storage"] = storage
    except Exception as exc:
        report = {
            "status": "Failed",
            "error": f"{type(exc).__name__}: {exc}"[:500],
            "source_type": "synthetic_demo",
            "source_label": "独立初始化演示（Mock 模拟数据）",
            "script_elapsed_seconds": round(time.monotonic() - started, 3),
        }
        if storage is not None:
            report["storage"] = storage
        exit_code = 1
    finally:
        if previous_db is not None:
            from src import app as demo_app

            demo_app.DB = previous_db
            demo_app.EXPORT_DIR = previous_export
        if temporary is not None:
            temporary.cleanup()

    if args.report and report is not None:
        target = Path(args.report).resolve()
        report["report_file"] = str(target)
        try:
            write_report(str(target), report)
        except OSError as exc:
            previous_error = report.get("error")
            message = f"Unable to write report: {type(exc).__name__}: {exc}"
            report.update(
                {
                    "status": "Failed",
                    "error": f"{previous_error}; {message}" if previous_error else message,
                }
            )
            exit_code = 1
    return report, exit_code


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    report, exit_code = run_demo(args)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
