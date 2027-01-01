#!/usr/bin/env python3
"""Zero-dependency CLI client for ColabWatch Hub (for local models, Agents, and terminal users).

Uses only Python 3 standard library. Configure once with:
  python colab_hub_cli.py config --url https://your-hub.example.com --api-key cwh_...
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path
from typing import Any

CONFIG_PATH = Path.home() / ".colab-hub" / "config.json"
IGNORE_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache", ".mypy_cache"}


def load_config() -> dict[str, str]:
    cfg: dict[str, str] = {}
    if CONFIG_PATH.is_file():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            cfg = {}
    url = os.environ.get("COLAB_HUB_URL") or cfg.get("url", "")
    key = os.environ.get("COLAB_HUB_API_KEY") or cfg.get("api_key", "")
    return {"url": url.rstrip("/"), "api_key": key}


def save_config(url: str, api_key: str) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(
        json.dumps({"url": url.rstrip("/"), "api_key": api_key.strip()}, indent=2),
        encoding="utf-8",
    )
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except OSError:
        pass


def resolve_conn(args: argparse.Namespace) -> tuple[str, str]:
    cfg = load_config()
    url = (getattr(args, "url", None) or cfg["url"]).rstrip("/")
    key = (getattr(args, "api_key", None) or cfg["api_key"]).strip()
    if not url or not key:
        sys.stderr.write(
            "Error: Missing Hub URL or API key. Run:\n"
            "  python colab_hub_cli.py config --url <HUB_URL> --api-key <API_KEY>\n"
            "or set COLAB_HUB_URL and COLAB_HUB_API_KEY environment variables.\n"
        )
        sys.exit(2)
    return url, key


def api_request(
    url: str,
    api_key: str,
    method: str,
    path: str,
    *,
    json_body: dict[str, Any] | None = None,
    raw_body: bytes | None = None,
    content_type: str | None = None,
    timeout: float = 120.0,
) -> tuple[int, bytes, dict[str, str]]:
    full_url = f"{url}{path}"
    headers = {"Authorization": f"Bearer {api_key}", "User-Agent": "colab-hub-cli/0.1"}
    body: bytes | None = raw_body
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif content_type:
        headers["Content-Type"] = content_type

    req = urllib.request.Request(full_url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read(), dict(resp.headers.items())
    except urllib.error.HTTPError as exc:
        err_bytes = exc.read()
        msg = err_bytes.decode("utf-8", errors="replace")
        try:
            parsed = json.loads(msg)
            msg = parsed.get("detail") or parsed.get("message") or msg
        except Exception:
            pass
        sys.stderr.write(f"HTTP {exc.code} {method} {path}: {msg}\n")
        sys.exit(1)
    except urllib.error.URLError as exc:
        sys.stderr.write(f"Connection failed ({full_url}): {exc.reason}\n")
        sys.exit(1)


def api_json(url: str, api_key: str, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
    _, data, _ = api_request(url, api_key, method, path, **kwargs)
    return json.loads(data.decode("utf-8"))


def build_multipart(fields: dict[str, str], file_field: str, filename: str, file_bytes: bytes) -> tuple[bytes, str]:
    boundary = f"----ColabHubBoundary{uuid.uuid4().hex}"
    parts: list[bytes] = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8")
        )
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    parts.append(
        (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
            f"Content-Type: {mime}\r\n\r\n"
        ).encode("utf-8")
    )
    parts.append(file_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def zip_directory(folder: Path, dest_zip: Path) -> None:
    with zipfile.ZipFile(dest_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(folder.rglob("*")):
            if any(part in IGNORE_DIRS for part in p.relative_to(folder).parts):
                continue
            if p.is_file():
                zf.write(p, p.relative_to(folder).as_posix())


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> list[str]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[str] = []
    root = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            norm = info.filename.replace("\\", "/").lstrip("/")
            if not norm or ".." in Path(norm).parts:
                continue
            target = (root / norm).resolve()
            if not str(target).startswith(str(root)):
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as dst:
                dst.write(src.read())
            extracted.append(norm)
    return extracted


def cmd_config(args: argparse.Namespace) -> None:
    save_config(args.url, args.api_key)
    print(f"Saved ColabWatch Hub config to {CONFIG_PATH}")


def cmd_overview(args: argparse.Namespace) -> None:
    url, key = resolve_conn(args)
    data = api_json(url, key, "GET", "/api/v1/overview")
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    acc = data["account"]
    c = data["counts"]
    print(f"ColabWatch Hub Overview ({url})")
    print(f"  CU Balance      : {acc.get('cu_balance')} CU (rate: {acc.get('consumption_rate_hourly')} CU/h)")
    print(f"  Auth State      : {'OK' if acc.get('auth_ok') else 'NOT_AUTH'} ({acc.get('auth_state')})")
    print(f"  Eligible GPUs   : {', '.join(acc.get('eligible_gpus') or []) or 'N/A'}")
    print(f"  Queued / Active : {c['queued']} queued, {c['active_total']} active across {c['pending_projects']} projects")
    print(f"  Completed/Failed: {c['completed']} completed, {c['failed']} failed")
    rt = acc.get("active_runtime") or {}
    if rt.get("gpu"):
        print(f"  Active Runtime  : {rt['gpu']} ({rt.get('session_name')}, jobs_run={rt.get('jobs_run', 0)})")
    for job in data.get("active_jobs") or []:
        print(f"  Running Job     : [{job['status']}] {job['id']} {job['project']}/{job['name']} ({job['progress_pct']}%)")


def do_download(url: str, key: str, job_id: str, out_dir: Path, zip_only: bool = False, single_file: str | None = None) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    if single_file:
        encoded = urllib.parse.quote(single_file.lstrip("/"), safe="/")
        _, data, _ = api_request(url, key, "GET", f"/api/v1/jobs/{job_id}/artifacts/file/{encoded}", timeout=300.0)
        dest = out_dir / Path(single_file).name
        dest.write_bytes(data)
        return {"job_id": job_id, "file": str(dest), "bytes": len(data)}

    _, data, _ = api_request(url, key, "GET", f"/api/v1/jobs/{job_id}/artifacts/download", timeout=600.0)
    zip_path = out_dir / f"{job_id}_artifacts.zip"
    zip_path.write_bytes(data)
    extracted: list[str] = []
    if not zip_only:
        extracted = safe_extract_zip(zip_path, out_dir)
    return {
        "job_id": job_id,
        "zip_path": str(zip_path),
        "bytes": len(data),
        "extracted_dir": str(out_dir) if not zip_only else None,
        "extracted_files": extracted,
    }


def do_wait(url: str, key: str, job_id: str, poll_sec: float = 3.0, quiet: bool = False) -> dict[str, Any]:
    last_log_id = 0
    last_sig = ""
    while True:
        job = api_json(url, key, "GET", f"/api/v1/jobs/{job_id}")["job"]
        logs = api_json(url, key, "GET", f"/api/v1/jobs/{job_id}/logs?after_id={last_log_id}&limit=200")["logs"]
        for entry in logs:
            last_log_id = int(entry["id"])
            if not quiet:
                print(f"[{entry['ts'][11:19]}] {entry['message']}", flush=True)
        sig = f"{job['status']}:{job['progress_pct']}:{job.get('progress_message')}"
        if sig != last_sig and not quiet:
            last_sig = sig
            print(f"--> Status: {job['status']} ({job['progress_pct']}%) - {job.get('progress_message') or ''}", flush=True)
        if job["status"] in ("completed", "failed", "cancelled"):
            return job
        time.sleep(poll_sec)


def cmd_submit(args: argparse.Namespace) -> None:
    url, key = resolve_conn(args)
    src = Path(args.path).resolve()
    if not src.exists():
        sys.stderr.write(f"Error: Path does not exist: {src}\n")
        sys.exit(2)

    tmp_zip: Path | None = None
    try:
        if src.is_dir():
            fd, tmp_name = tempfile.mkstemp(prefix="colab_hub_bundle_", suffix=".zip")
            os.close(fd)
            tmp_zip = Path(tmp_name)
            zip_directory(src, tmp_zip)
            upload_name = f"{src.name}.zip"
            file_bytes = tmp_zip.read_bytes()
            job_type = "archive"
        else:
            upload_name = src.name
            file_bytes = src.read_bytes()
            job_type = args.job_type or "auto"

        fields: dict[str, str] = {
            "project": args.project,
            "name": args.name or src.stem,
            "job_type": job_type,
            "priority": str(args.priority),
            "high_mem": "true" if args.high_mem else "false",
            "output_dir": args.output_dir,
            "timeout_minutes": str(args.timeout_minutes),
        }
        if args.gpus:
            fields["gpu_preferences"] = args.gpus
        if args.entrypoint:
            fields["entrypoint"] = args.entrypoint
        if args.pip:
            fields["pip_packages"] = args.pip
        if args.env:
            env_map: dict[str, str] = {}
            for item in args.env:
                if "=" not in item:
                    sys.stderr.write(f"Invalid --env entry (expected KEY=VAL): {item}\n")
                    sys.exit(2)
                k, v = item.split("=", 1)
                env_map[k] = v
            fields["env_vars"] = json.dumps(env_map)

        body, ctype = build_multipart(fields, "file", upload_name, file_bytes)
        res = api_json(url, key, "POST", "/api/v1/jobs", raw_body=body, content_type=ctype, timeout=300.0)
        job = res["job"]
    finally:
        if tmp_zip and tmp_zip.is_file():
            tmp_zip.unlink(missing_ok=True)

    if not args.wait:
        if args.json:
            print(json.dumps(job, indent=2, ensure_ascii=False))
        else:
            print(f"Submitted job {job['id']} ({job['project']}/{job['name']}) -> status={job['status']}")
        return

    final_job = do_wait(url, key, job["id"], quiet=args.json)
    dl_info = None
    if args.download and final_job.get("has_artifacts"):
        dl_info = do_download(url, key, job["id"], Path(args.download), zip_only=args.zip_only)

    if args.json:
        print(json.dumps({"job": final_job, "download": dl_info}, indent=2, ensure_ascii=False))
    else:
        print(f"\nFinished: {final_job['id']} status={final_job['status']} gpu={final_job.get('assigned_gpu')}")
        if dl_info:
            print(f"Artifacts saved to: {dl_info['extracted_dir'] or dl_info['zip_path']} ({len(dl_info.get('extracted_files') or [])} files)")
    if final_job["status"] != "completed":
        sys.exit(1)


def cmd_jobs(args: argparse.Namespace) -> None:
    url, key = resolve_conn(args)
    qs = {}
    if args.status:
        qs["status"] = args.status
    if args.project:
        qs["project"] = args.project
    qs["limit"] = str(args.limit)
    path = "/api/v1/jobs?" + urllib.parse.urlencode(qs)
    data = api_json(url, key, "GET", path)
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    for j in data["jobs"]:
        print(
            f"{j['id']}  {j['status']:<11}  {j['progress_pct']:>3}%  "
            f"{(j.get('assigned_gpu') or ','.join(j['gpu_preferences'])):<12}  {j['project']}/{j['name']}"
        )


def cmd_status(args: argparse.Namespace) -> None:
    url, key = resolve_conn(args)
    job = api_json(url, key, "GET", f"/api/v1/jobs/{args.job_id}")["job"]
    if args.json:
        print(json.dumps(job, indent=2, ensure_ascii=False))
        return
    print(f"Job {job['id']} ({job['project']}/{job['name']})")
    print(f"  Status    : {job['status']} ({job['progress_pct']}%)")
    print(f"  GPU       : {job.get('assigned_gpu') or 'pending'} (pref: {' > '.join(job['gpu_preferences'])})")
    print(f"  Message   : {job.get('progress_message') or '—'}")
    if job.get("error_message"):
        print(f"  Error     : {job['error_message']}")
    if job.get("artifact_files"):
        print(f"  Artifacts : {len(job['artifact_files'])} files ({job['artifact_size_bytes']} bytes)")
        for f in job["artifact_files"]:
            print(f"    - {f['path']} ({f['size']} bytes)")


def cmd_logs(args: argparse.Namespace) -> None:
    url, key = resolve_conn(args)
    data = api_json(url, key, "GET", f"/api/v1/jobs/{args.job_id}/logs?after_id={args.after_id}&limit={args.limit}")
    if args.json:
        print(json.dumps(data, indent=2, ensure_ascii=False))
        return
    for entry in data["logs"]:
        print(f"[{entry['ts'][11:19]}] [{entry['level']}] {entry['message']}")


def cmd_wait(args: argparse.Namespace) -> None:
    url, key = resolve_conn(args)
    final_job = do_wait(url, key, args.job_id, quiet=args.json)
    dl_info = None
    if args.download and final_job.get("has_artifacts"):
        dl_info = do_download(url, key, args.job_id, Path(args.download), zip_only=args.zip_only)
    if args.json:
        print(json.dumps({"job": final_job, "download": dl_info}, indent=2, ensure_ascii=False))
    elif dl_info:
        print(f"Downloaded artifacts to {dl_info['extracted_dir'] or dl_info['zip_path']}")
    if final_job["status"] != "completed":
        sys.exit(1)


def cmd_download(args: argparse.Namespace) -> None:
    url, key = resolve_conn(args)
    info = do_download(url, key, args.job_id, Path(args.out), zip_only=args.zip_only, single_file=args.file)
    if args.json:
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        print(f"Downloaded artifacts for {args.job_id} -> {info.get('extracted_dir') or info.get('file') or info.get('zip_path')}")


def cmd_cancel(args: argparse.Namespace) -> None:
    url, key = resolve_conn(args)
    res = api_json(url, key, "POST", f"/api/v1/jobs/{args.job_id}/cancel")
    if args.json:
        print(json.dumps(res, indent=2, ensure_ascii=False))
    else:
        print(f"Job {args.job_id}: status={res['job']['status']}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="colab-hub", description="ColabWatch Hub local CLI client")
    parser.add_argument("--url", help="Override ColabWatch Hub base URL")
    parser.add_argument("--api-key", help="Override API key")
    sub = parser.add_subparsers(dest="command", required=True)

    p_cfg = sub.add_parser("config", help="Save Hub URL and API key locally")
    p_cfg.add_argument("--url", required=True, help="Hub base URL (e.g. https://colab.example.com)")
    p_cfg.add_argument("--api-key", required=True, help="API key generated from Web Admin UI (cwh_...)")
    p_cfg.set_defaults(func=cmd_config)

    p_ov = sub.add_parser("overview", help="Show CU balance, queued projects, and running jobs")
    p_ov.add_argument("--json", action="store_true")
    p_ov.set_defaults(func=cmd_overview)

    p_sub = sub.add_parser("submit", help="Submit a script, folder, zip, or .ipynb notebook")
    p_sub.add_argument("path", help="Local .py, .zip, .ipynb file, or project directory")
    p_sub.add_argument("--project", default="default", help="Project name")
    p_sub.add_argument("--name", default="", help="Job name")
    p_sub.add_argument("--job-type", default="auto", choices=["auto", "script", "archive", "notebook"])
    p_sub.add_argument("--gpus", default="", help="Comma-separated GPU priority e.g. G4,H100,A100,L4")
    p_sub.add_argument("--high-mem", action="store_true")
    p_sub.add_argument("--priority", type=int, default=50)
    p_sub.add_argument("--entrypoint", default="", help="Startup command for scripts/archives")
    p_sub.add_argument("--pip", default="", help="Comma-separated pip packages")
    p_sub.add_argument("--env", action="append", default=[], help="Environment variable KEY=VALUE (repeatable)")
    p_sub.add_argument("--output-dir", default="/content/outputs")
    p_sub.add_argument("--timeout-minutes", type=int, default=180)
    p_sub.add_argument("--wait", action="store_true", help="Wait for job completion while streaming logs")
    p_sub.add_argument("--download", default="", help="Download (and extract) artifacts into this directory when --wait finishes")
    p_sub.add_argument("--zip-only", action="store_true", help="Keep artifacts.zip without extracting")
    p_sub.add_argument("--json", action="store_true")
    p_sub.set_defaults(func=cmd_submit)

    p_jobs = sub.add_parser("jobs", help="List jobs")
    p_jobs.add_argument("--status", default="")
    p_jobs.add_argument("--project", default="")
    p_jobs.add_argument("--limit", type=int, default=50)
    p_jobs.add_argument("--json", action="store_true")
    p_jobs.set_defaults(func=cmd_jobs)

    p_st = sub.add_parser("status", help="Inspect a job's status and artifacts")
    p_st.add_argument("job_id")
    p_st.add_argument("--json", action="store_true")
    p_st.set_defaults(func=cmd_status)

    p_lg = sub.add_parser("logs", help="Read job logs")
    p_lg.add_argument("job_id")
    p_lg.add_argument("--after-id", type=int, default=0)
    p_lg.add_argument("--limit", type=int, default=500)
    p_lg.add_argument("--json", action="store_true")
    p_lg.set_defaults(func=cmd_logs)

    p_wt = sub.add_parser("wait", help="Wait for job completion and optionally download results")
    p_wt.add_argument("job_id")
    p_wt.add_argument("--download", default="", help="Directory to save and extract finished artifacts")
    p_wt.add_argument("--zip-only", action="store_true")
    p_wt.add_argument("--json", action="store_true")
    p_wt.set_defaults(func=cmd_wait)

    p_dl = sub.add_parser("download", help="Download finished artifacts from server")
    p_dl.add_argument("job_id")
    p_dl.add_argument("--out", default="./colab-results", help="Destination directory")
    p_dl.add_argument("--zip-only", action="store_true", help="Do not extract zip")
    p_dl.add_argument("--file", default="", help="Download a single relative file path inside the archive")
    p_dl.add_argument("--json", action="store_true")
    p_dl.set_defaults(func=cmd_download)

    p_cn = sub.add_parser("cancel", help="Cancel a queued or running job")
    p_cn.add_argument("job_id")
    p_cn.add_argument("--json", action="store_true")
    p_cn.set_defaults(func=cmd_cancel)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
