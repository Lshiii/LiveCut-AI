"""Verify the already launched packaged synthetic demo through its real browser UI.

External test dependency: playwright==1.65.3 and its installed Chromium browser.
All writes originate in the UI. No response interception, model calls, or service startup.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID


def main():
    from playwright.sync_api import expect, sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18180")
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--channel", "--browser-channel", dest="browser_channel",
                        help="Optional installed Chrome/Edge channel for local checks")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    args = parser.parse_args()
    origin = urlsplit(args.base_url)
    if (origin.scheme != "http" or origin.hostname not in {"127.0.0.1", "localhost"}
            or origin.username or origin.password or origin.path not in {"", "/"}
            or origin.query or origin.fragment):
        parser.error("Only a local HTTP workbench origin is accepted")
    if str(UUID(args.job_id)) != args.job_id:
        parser.error("Provide the canonical prepared job UUID")
    base = args.base_url.rstrip("/")
    args.output_dir.mkdir(parents=True, exist_ok=False)
    errors, mutations, external_hosts = [], [], set()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, **(
            {"channel": args.browser_channel} if args.browser_channel else {}))
        context = browser.new_context(accept_downloads=True, viewport={"width": 1440, "height": 1000})
        page = context.new_page()
        page.set_default_timeout(30_000)
        page.on("pageerror", lambda error: errors.append(str(error)))

        def read(path):
            response = context.request.get(base + path, timeout=15_000)
            assert response.status == 200, (path, response.status)
            return response.json()

        # Verify the source before permitting any UI mutation, so this cannot edit a user's job.
        mode = read("/api/workbench-mode")
        assert mode == {"demo": True}, mode
        job = read(f"/api/jobs/{args.job_id}")
        assert job["id"] == args.job_id and job["status"] == "REVIEW_READY"
        requests = read(f"/api/jobs/{args.job_id}/clip-requests")["items"]
        assert len(requests) == 1, "A fresh demo must have exactly one seeded request"
        initial = requests[0]
        request_id = str(UUID(initial["id"]))
        path = f"/api/clip-requests/{request_id}"
        assert initial["job_id"] == args.job_id and initial["video_id"] == job["video_id"]
        assert initial["status"] == "PLAN_READY" and initial["revision"] == 0
        assert initial["review_mode"] == "independent_v1"
        assert initial["budget"] == {"max_text_calls": 3, "text_calls_reserved": 3}
        outputs = initial["plan"]["outputs"]
        assert [(row["output_id"], row["status"], row["enabled"]) for row in outputs] == [
            ("output-001", "FOUND", False), ("output-002", "NEEDS_REVIEW", False)]
        parts = outputs[0]["parts"]
        assert parts == [{"start_utterance_id": "u1", "end_utterance_id": "u1", "start_ms": 0, "end_ms": 4500}]
        assert initial["confirmed_revisions"] == []
        assert read(path + "/exports")["items"] == []
        video = read(f"/api/videos/{job['video_id']}")
        assert video["original_filename"] == "演示素材-缓存课程.mp4"
        assert video["content_hash"] == initial["source"]["video_sha256"]

        def requested(request):
            url = urlsplit(request.url)
            if url.scheme in {"http", "https"} and url.netloc != origin.netloc:
                external_hosts.add(url.hostname)
            if request.method not in {"GET", "HEAD", "OPTIONS"}:
                mutations.append({"method": request.method, "path": url.path, "body": request.post_data_json})

        page.on("request", requested)

        def click_response(label, method, target):
            with page.expect_response(lambda response: urlsplit(response.url).path == target
                                      and response.request.method == method) as observed:
                page.get_by_role("button", name=label, exact=True).click()
            response = observed.value
            assert response.status == 200, (target, response.status)
            return response.json()

        try:
            page.goto(f"{base}/?job={args.job_id}", wait_until="networkidle")
            expect(page.get_by_role("heading", name="免密钥演示", exact=True)).to_be_visible()
            page.locator("#demo-open-review").click()
            panel = page.locator(f"#intent-page-{args.job_id}-review")
            expect(panel).to_be_visible()
            chosen = panel.locator(f"#intent-output-{args.job_id}-output-001")
            expect(chosen.locator('[data-status="FOUND"]')).to_be_visible()
            expect(panel.locator('[data-status="NEEDS_REVIEW"]')).to_be_visible()
            chosen.get_by_role("checkbox").check()
            saved = click_response("保存方案", "PUT", path + "/plan")
            assert saved["id"] == request_id and saved["revision"] == 1
            assert re.fullmatch("[a-f0-9]{64}", saved["plan_hash"])
            expected_outputs = json.loads(json.dumps(outputs))
            expected_outputs[0]["enabled"] = True
            assert saved["plan"]["outputs"] == expected_outputs
            assert saved["budget"] == initial["budget"]
            identity = {"revision": saved["revision"], "plan_hash": saved["plan_hash"]}
            confirmed = click_response("确认所选目标", "POST", path + "/confirm")
            assert confirmed["id"] == request_id and confirmed["revision"] == 1
            assert confirmed["plan_hash"] == identity["plan_hash"] and confirmed["confirmed_revisions"] == [1]
            batch = click_response("生成独立 MP4", "POST", path + "/exports")
            assert batch["clip_request_id"] == request_id and batch["job_id"] == args.job_id
            assert batch["video_id"] == job["video_id"] and batch["approved_revision"] == 1
            assert len(batch["clips"]) == 1
            link = page.get_by_role("link", name="下载 MP4", exact=True)
            expect(link).to_be_visible(timeout=120_000)
            exported = read(f"/api/exports/{batch['id']}")
            assert exported["status"] == "SUCCEEDED" and exported["approved_revision"] == 1
            assert exported["clip_request_id"] == request_id and len(exported["clips"]) == 1
            clip = exported["clips"][0]
            assert clip["status"] == "SUCCEEDED" and (clip["start_ms"], clip["end_ms"]) == (0, 4500)
            assert link.get_attribute("href") == clip["download_url"]
            with page.expect_download() as downloading:
                link.click()
            download = downloading.value
            assert download.failure() is None
            output = args.output_dir / "browser-export.mp4"
            download.save_as(output)
            assert output.stat().st_size == clip["size_bytes"] > 0
            assert mutations == [
                {"method": "PUT", "path": path + "/plan", "body": {"base_revision": 0, "outputs": expected_outputs}},
                {"method": "POST", "path": path + "/confirm", "body": identity},
                {"method": "POST", "path": path + "/exports", "body": {**identity, "profile": "h264-aac-v1"}},
            ], "UI must only save, confirm and export this same prepared request"
            final = read(path)
            assert final["revision"] == 1 and final["plan_hash"] == identity["plan_hash"]
            assert final["budget"] == initial["budget"] and final["confirmed_revisions"] == [1]
            assert read(f"/api/jobs/{args.job_id}/clip-requests")["items"][0]["id"] == request_id
            assert not errors and not external_hosts, (errors, sorted(external_hosts))
            page.screenshot(path=str(args.output_dir / "browser-export.png"), full_page=True)
            browser_version = browser.version
        except Exception:
            page.screenshot(path=str(args.output_dir / "failure.png"), full_page=True)
            raise
        finally:
            browser.close()

    metadata = json.loads(subprocess.check_output([
        args.ffprobe, "-v", "error", "-show_entries", "format=duration:stream=codec_name",
        "-of", "json", str(output)], timeout=20))
    seconds = float(metadata["format"]["duration"])
    assert math.isfinite(seconds) and abs(seconds - 4.5) <= 0.08
    assert [stream["codec_name"] for stream in metadata["streams"]] == ["h264", "aac"]
    decoded = subprocess.run([args.ffmpeg, "-v", "error", "-xerror", "-i", str(output), "-f", "null", "-"],
                             capture_output=True, check=True, timeout=30)
    assert not decoded.stderr, "Full export decode reported errors"
    with output.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    report = {"schema_version": 1, "data_kind": "packaged_demo_browser_acceptance", "synthetic": True,
              "browser": browser_version, "job_id": args.job_id, "request_id": request_id, "revision": 1,
              "plan_hash": identity["plan_hash"], "model_calls_reserved": 3, "ui_mutations": len(mutations),
              "export_id": exported["id"], "export_status": exported["status"], "export_bytes": output.stat().st_size,
              "export_sha256": digest, "expected_seconds": 4.5, "actual_seconds": seconds, "full_decode": "PASSED"}
    (args.output_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
