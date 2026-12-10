"""Original upstream PDF uploads without durable drafts, isolated from real data/network."""
from pathlib import Path
import os
import shutil
import subprocess
import sys

import pytest


SCENARIO = r'''
from mathbank.ai_timeouts import DOCUMENT_AI_TIMEOUT_SECONDS
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
import re
import time
import uuid

import pytest
import requests
requests.sessions.Session.request = lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("No live network"))
import pymupdf as fitz
from PIL import Image, ImageDraw
from fastapi.testclient import TestClient
from mathbank.document_projects import DocumentProjectStore
from mathbank.document_task_store import DocumentTaskStore, DurableDocumentTasks
from mathbank.ai_providers import resolve_text_provider
import main
from mathbank.database import SessionLocal, Question, engine

ROOT = Path.cwd().resolve()
assert Path(main.__file__).resolve().parent == ROOT
assert Path(engine.url.database).resolve() == ROOT / "math_question_bank.db"
assert not (ROOT / ".env").exists()
assert main.PDF_CLOUD_ONLY is True
STRATEGY = os.environ["MATHBANK_ISOLATED_PDF_STRATEGY"]
RETRY = os.environ.get("MATHBANK_ISOLATED_PDF_RETRY", "")
IMAGE_PAPER = os.environ.get("MATHBANK_ISOLATED_IMAGE_PAPER") == "1"
SCREENSHOT_MODE = os.environ.get("MATHBANK_ISOLATED_ANSWER_SCREENSHOTS", "")
CURRICULUM = {"必修二": {"9. 统计": ["9.2 用样本估计总体"]}}
main.METADATA_CACHE = {"curriculum_version": "A", "curriculum": CURRICULUM}
main.schedule_database_export = lambda *_a, **_k: None
provider = resolve_text_provider("deepseek-flash", {"DEEPSEEK_API_KEY": "fake-offline-only"})
main.resolve_text_provider = lambda *_a, **_k: provider
main.DOCUMENT_TASKS.shutdown()
task_store = DocumentTaskStore(ROOT / ".system_generated" / "document_tasks")
main.DOCUMENT_TASK_STORE = task_store
main.DOCUMENT_TASKS = DurableDocumentTasks(store=task_store, transient_document_types={"pdf"},
    on_snapshot=main._sync_document_project, max_workers=1, max_queue=1)
main.DOCUMENT_TASK_INPUTS = {}
projects = DocumentProjectStore(ROOT / ".system_generated" / "document_projects")
main.DOCUMENT_PROJECTS = projects

def forbidden(*_a, **_k):
    raise AssertionError("Original cloud upload entered new local assembly/cache/persistence")

import mathbank.document_project_draft as local_draft
import mathbank.pdf_fragment_draft as fragments
import mathbank.pdf_local_draft as local_rules
import mathbank.pdf_hybrid_request as hybrid
import mathbank.pdf_legacy_parse as legacy
import mathbank.pdf_split_parallel as hybrid_parallel
import mathbank.document_project_parse as parse_cache
local_draft.execute_pdf_local_draft = forbidden
fragments.prepare_pdf_fragment_draft = forbidden
local_rules.prepare_pdf_local_draft = forbidden
# The original upstream flow is allowed to plan native/transcription hybrid
# requests. This source has no reliability witness, so it must retain the
# original full-body API route rather than invent a reliable local card.
hybrid.request_pdf_hybrid = forbidden
legacy.prepare_pdf_task_plan = forbidden
legacy.request_pdf_hybrid = forbidden
legacy.request_pdf_parallel_split = forbidden
hybrid_parallel.request_pdf_parallel_split = forbidden
parse_cache.run_project_legacy_parse = forbidden

source = "一、解答题\n1. 识图原文甲：请计算一加一。\n2. 识图原文乙：请计算二加二。"
image_page_sources = [
    r"1. 已知 $x=1$，计算 $x+1$。" + "\n[插图待补: 图1]\n2. 已知 $x=2$，计算 $x+x$。",
    r"3. 计算 $3^2$。",
    "参考答案\n1. $2$。\n2. $4$。",
]
main.inspect_and_extract_pdf = lambda *_a, **_k: {
    "pdf_type": "scanned", "pages": [
        {"page_index": index, "needs_ocr": True, "markdown": ""}
        for index in range(len(image_page_sources) if IMAGE_PAPER else 1)]}
ocr_calls = []
def ocr(path, **kwargs):
    ocr_calls.append({"strategy": "force_ocr", "path": str(path)})
    return source
main.ocr_pdf_page_image = ocr
import mathbank.pdf_page_vision as page_vision
def joint_ocr(path, info, **kwargs):
    assert kwargs.get("structured_fragments", False) is False
    assert "on_response" not in kwargs, "No persistent OCR archive without a project"
    index = info["page_index"]
    ocr_calls.append({"strategy": "layout_aware", "path": str(path), "page_index": index})
    figures = [{"slot": "图1", "bbox": [200, 200, 550, 550], "candidate_ids": [],
                "review_required": False, "review_reason": ""}] if IMAGE_PAPER and index == 0 else []
    return page_vision._validated_page({"markdown": image_page_sources[index] if IMAGE_PAPER else source,
        "figures": figures, "ignored_candidates": [],
        "page_complete": True, "warnings": []}, info)
page_vision.request_pdf_page = joint_ocr
# The fixture has no regional candidate; force the full-page v1 protocol.
import mathbank.pdf_native_regions as regional
regional.plan_pdf_regions = lambda *_a, **_k: None

cloud_questions = [
    {"source_number": 1, "content": "API完整题干甲：请计算一加一。", "answer_markdown": "[EXTRACTED_ORIGINAL]API原答案甲：二。",
     "question_type": "detailed_answer", "difficulty": "normal", "category_compulsory": "必修二",
     "category_chapter": "9. 统计", "category_knowledge": "9.2 用样本估计总体"},
    {"source_number": 2, "content": "API完整题干乙：请计算二加二。", "answer_markdown": "[EXTRACTED_ORIGINAL]API原答案乙：四。",
     "question_type": "detailed_answer", "difficulty": "normal", "category_compulsory": "必修二",
     "category_chapter": "9. 统计", "category_knowledge": "9.2 用样本估计总体"},
]
if IMAGE_PAPER:
    cloud_questions[0].update(content=r"已知 $x=1$，计算 $x+1$。" + "\n[插图待补: 图1]",
                              answer_markdown="[EXTRACTED_ORIGINAL]$2$。")
    cloud_questions[1].update(content=r"已知 $x=2$，计算 $x+x$。",
                              answer_markdown="[EXTRACTED_ORIGINAL]$4$。")
    cloud_questions.append({**cloud_questions[1], "source_number": 3,
                            "content": r"计算 $3^2$。", "answer_markdown": ""})
class Reply:
    status_code = 200
    headers = {}
    def json(self):
        return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(
            {"questions": cloud_questions}, ensure_ascii=False)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}}

api_calls = []
def post(config, payload, **kwargs):
    assert config is provider
    expected_source = source if STRATEGY == "layout_aware" else "<!-- MATHBANK_PDF_PAGE:1 -->\n" + source
    transcribed = payload["messages"][1]["content"].strip()
    if IMAGE_PAPER:
        offsets = [transcribed.index(phrase) for phrase in ("1. 已知", "2. 已知", "3. 计算", "参考答案")]
        assert offsets == sorted(offsets)
        placed = re.search(r"!\[[^\]]*\]\(/static/test_uploads/tmp/[^)]+\)", transcribed)
        assert placed and offsets[0] < placed.start() < offsets[1], transcribed
        cloud_questions[0]["content"] = r"已知 $x=1$，计算 $x+1$。" + "\n" + placed.group()
    else:
        assert transcribed == expected_source
    assert "content" in payload["messages"][0]["content"]
    assert "answer_markdown" in payload["messages"][0]["content"]
    assert payload["response_format"] == {"type": "json_object"}
    assert payload["temperature"] == 0.2 and payload["max_tokens"] == 65536
    assert kwargs["timeout"] == DOCUMENT_AI_TIMEOUT_SECONDS
    assert kwargs["retry_connection"] is False and kwargs["allow_redirects"] is False
    assert not payload.get("stream")
    api_calls.append(deepcopy(payload))
    if RETRY and len(api_calls) <= 2:
        reply = Reply()
        reply.status_code = 401 if RETRY == "permanent" else 503
        reply.headers = {"Retry-After": "0"}
        return reply
    return Reply()
main.post_chat_completion = post

with fitz.open() as pdf:
    page = pdf.new_page(width=300, height=400)
    page.insert_text((30, 40), "isolated PDF fixture")
    raw = pdf.tobytes()

options = {"generate_answers": False, "page_range": None, "pdf_strategy": STRATEGY,
    "pdf_verify_suspicions": False, "paper_title": "cloud-only-fixture"}
old = projects.create(raw, "fixture.pdf", options, CURRICULUM, "old-local-task")
old_id = old["project_id"]
old_draft = {"questions": [{"content": "旧工程人工题干，不应作为新API结果", "answer_markdown": "旧稿答案"}],
    "paperTitle": "old-work", "pageImages": [], "pageNumbers": [], "diagnostics": {}}
projects.save_baseline(old_id, old_draft)
projects.save_draft(old_id, old_draft, 0)
projects.sync_task(old_id, {"task_id": "old-local-task", "document_type": "pdf", "status": "completed",
    "data": old_draft["questions"], "pdf_resume_state": {"transcription_protocol": "mathbank.pdf-page-fragments.v2"}})
assert projects.find_existing(hashlib.sha256(raw).hexdigest())[0]["options"] == options
old_tree = {str(path.relative_to(projects.root)): path.read_bytes()
            for path in projects.root.rglob("*") if path.is_file()}
# If the new upload tries reuse or any new project write, fail immediately.
projects.find_existing = forbidden
projects.create = forbidden
projects.save_draft = forbidden
projects.sync_task = forbidden

def settled(client, task_id, expected="completed"):
    until = time.monotonic() + 20
    while time.monotonic() < until:
        reply = client.get(f"/api/tasks/{task_id}/status")
        assert reply.status_code == 200, reply.text
        state = reply.json()
        if state.get("status") in {"completed", "error", "cancelled"}:
            assert state["status"] == expected, state
            with main.DOCUMENT_TASKS._lock:
                record = main.DOCUMENT_TASKS._records[task_id]
                if record.future is None:
                    return state
        time.sleep(.01)
    raise AssertionError("isolated task did not settle")

with TestClient(main.app) as client:
    client.headers.update({"X-Local-Token": main.LOCAL_TOKEN})
    request_id = str(uuid.uuid4())
    upload_fields = {"client_request_id": request_id, "pdf_strategy": STRATEGY,
                     "pdf_verify_suspicions": "false", "paper_title": "cloud-only-fixture"}
    if SCREENSHOT_MODE:
        upload_fields.update(pdf_answer_screenshots=SCREENSHOT_MODE, generate_answers="true")
        from mathbank import pdf_answer_screenshots as screenshots
        if SCREENSHOT_MODE == "false":
            screenshots.prefer_answer_screenshots = forbidden
    if IMAGE_PAPER:
        upload_fields.update(paper_title="多页图片试卷", generate_answers="true")
        endpoint = "/api/upload/image-paper-task"
        image_files = []
        for i, (filename, kind) in enumerate([("01.JPG", "JPEG"), ("02.jpeg", "JPEG"), ("03.png", "PNG")]):
            with Image.new("RGB", (850, 1000), "white") as image, io.BytesIO() as data:
                draw = ImageDraw.Draw(image)
                draw.text((40, 35), f"Math worksheet page {i + 1}", fill="black")
                if i == 0:
                    draw.polygon([(200, 220), (400, 510), (245, 490)], outline="black", width=4)
                image.save(data, format=kind)
                image_files.append(("files", (filename, data.getvalue(), "image/" + kind.lower())))
        bad = client.post(endpoint, files=[image_files[0], ("files", ("broken.png", b"invalid", "image/png"))],
                          data=upload_fields)
        assert bad.status_code == 400 and "第 2 张图片" in bad.json()["detail"], bad.text
        assert not ocr_calls
        upload = client.post(endpoint, files=image_files, data=upload_fields)
    else:
        upload = client.post("/api/upload/pdf-task", files={"file": ("fixture.pdf", raw, "application/pdf")},
                             data=upload_fields)
    assert upload.status_code == 200, upload.text
    assert "project_id" not in upload.json() and not upload.json().get("reused_project")
    task_id = upload.json()["task_id"]
    if SCREENSHOT_MODE:
        task = settled(client, task_id)
        assert len(task["data"]) == (3 if IMAGE_PAPER else 2)
        saved_options = main.DOCUMENT_TASKS.snapshot(task_id)["document_input"]["options"]
        assert saved_options["pdf_answer_screenshots"] is (SCREENSHOT_MODE == "true")
        if SCREENSHOT_MODE == "true":
            assert task["generate_answers"] is False
            assert "pdf_answer_screenshots" in task["diagnostics"]
            assert all(not row["answer_markdown"] and row["document_import_answer_screenshot_pending"]
                       for row in task["data"])
            assert task["data"][0]["document_import_answer_transcription"]
        else:
            assert task["generate_answers"] is True
            assert "pdf_answer_screenshots" not in task["diagnostics"]
            assert task["data"][0]["answer_markdown"]
        print("SCREENSHOT_MODE_OK=1")
        main.DOCUMENT_TASKS.shutdown()
        raise SystemExit(0)
    if IMAGE_PAPER:
        duplicate = client.post(endpoint, files=image_files, data=upload_fields)
        assert duplicate.status_code == 200 and duplicate.json()["task_id"] == task_id, duplicate.text
        task = settled(client, task_id)
        assert len(api_calls) == 1 and sorted(row["page_index"] for row in ocr_calls) == [0, 1, 2]
        assert task["page_numbers"] == [1, 2, 3] and task["generate_answers"] is True
        assert [row["answer_markdown"] for row in task["data"]] == ["$2$。", "$4$。", ""], task["data"]
        assert r"$x=1$" in task["data"][0]["content"]
        assert "/static/test_uploads/" in task["data"][0]["content"], task["diagnostics"].get("pdf_layout")
        assert task["data"][0]["source"] == "多页图片试卷"
        with SessionLocal() as db:
            assert db.query(Question).count() == 0
        edited = task["data"][0]
        saved = client.post("/api/questions", data={
            "content": edited["content"] + "\n已人工校对。",
            "question_type": edited["question_type"], "difficulty": edited["difficulty"],
            "answer_markdown": edited["answer_markdown"], "source": edited["source"],
        })
        assert saved.status_code == 200 and saved.json()["question"]["answer_markdown"] == "$2$。", saved.text
        cancellation_id = str(uuid.uuid4())
        cancel = client.post("/api/tasks/cancel-by-request", json={"client_request_id": cancellation_id})
        assert cancel.status_code == 200
        cancelled = client.post(endpoint, files=image_files, data={**upload_fields, "client_request_id": cancellation_id})
        assert cancelled.status_code == 200
        settled(client, cancelled.json()["task_id"], "cancelled")
        assert len(ocr_calls) == 3 and len(api_calls) == 1
        print("IMAGE_PAPER_OK=1")
        main.DOCUMENT_TASKS.shutdown()
        raise SystemExit(0)
    if RETRY:
        failed = settled(client, task_id, "error")
        assert len(ocr_calls) == 1
        assert "pdf_split_resume_state" not in failed
        if RETRY == "permanent":
            assert len(api_calls) == 1 and not failed["can_resume"]
            assert client.post(f"/api/tasks/{task_id}/resume").status_code == 409
            print("PDF_RETRY_BLOCKED=permanent")
        else:
            assert len(api_calls) == 2 and failed["can_resume"]
            assert failed["resume_action"] == "retry_split"
            if RETRY == "changed_asset":
                asset = ROOT / failed["page_images"][0].lstrip("/")
                asset.write_bytes(asset.read_bytes() + b"changed")
            resumed = client.post(f"/api/tasks/{task_id}/resume")
            assert resumed.status_code == 200 and resumed.json()["task_id"] == task_id
            if RETRY == "changed_asset":
                invalid = settled(client, task_id, "error")
                assert len(ocr_calls) == 1 and len(api_calls) == 2 and not invalid["can_resume"]
                print("PDF_RETRY_BLOCKED=changed_asset")
            else:
                task = settled(client, task_id)
                assert len(ocr_calls) == 1 and len(api_calls) == 3
                assert api_calls[0] == api_calls[1] == api_calls[2]
                assert [row["content"] for row in task["data"]] == [row["content"] for row in cloud_questions]
                assert all("API原答案" in row["answer_markdown"] for row in task["data"])
                assert task["page_images"] == failed["page_images"]
                assert task["diagnostics"]["pdf_splitting"]["calls"] == 1
                assert task["diagnostics"]["pdf_splitting"]["max_attempts"] == 1
                assert not task["can_resume"] and not list(task_store.root.iterdir())
                print("PDF_RETRY_OK=1")
        main.DOCUMENT_TASKS.shutdown()
        raise SystemExit(0)
    task = settled(client, task_id)
    assert len(ocr_calls) == len(api_calls) == 1, (ocr_calls, api_calls)
    assert ocr_calls[0]["strategy"] == STRATEGY
    assert len(task["data"]) == 2
    assert [row["content"] for row in task["data"]] == [row["content"] for row in cloud_questions]
    assert all("API原答案" in row["answer_markdown"] for row in task["data"]), task["data"]
    assert all("project_card_id" not in row and "import_project_id" not in row for row in task["data"])
    assert not set(task["diagnostics"]) & {"pdf_cloud_api", "pdf_local_draft", "pdf_draft_metadata",
        "pdf_project_legacy_parse", "pdf_legacy_requests", "pdf_parallel_split", "pdf_figure_review"}
    assert task["diagnostics"]["pdf_splitting"]["calls"] == 1
    assert task["diagnostics"]["pdf_splitting"]["max_attempts"] == 2
    if STRATEGY == "layout_aware":
        assert task["diagnostics"]["pdf_hybrid"]["mode"] == "original"
        assert task["diagnostics"]["pdf_source_verification"]["status"] == "disabled"
    else:
        assert "pdf_hybrid" not in task["diagnostics"]
    assert all("[EXTRACTED_ORIGINAL]" not in row["answer_markdown"] for row in task["data"])
    assert task["source_available"] is True and task["page_images"]
    assert "project_id" not in main.DOCUMENT_TASKS.snapshot(task_id)
    assert main.DOCUMENT_TASK_INPUTS[task_id] == raw
    download = client.get(f"/api/tasks/{task_id}/source")
    assert download.status_code == 200 and download.content == raw
    assert client.get("/api/document-projects").json() == {"projects": []}
    assert client.post(f"/api/document-projects/{old_id}/open").status_code == 404
    assert {str(path.relative_to(projects.root)): path.read_bytes()
            for path in projects.root.rglob("*") if path.is_file()} == old_tree
    assert list(task_store.root.iterdir()) == [], "PDF task/source/result must never be persisted"
    current = deepcopy(task["data"])
    current[0]["content"] += "教师在本页编辑。"
    # Client-side working edits stay in the active page. Reading immutable
    # task output is still allowed and must not write a local working draft.
    assert client.get(f"/api/tasks/{task_id}/status").json()["data"][0]["content"] == cloud_questions[0]["content"]
    assert current[0]["content"].endswith("教师在本页编辑。")
    assert list(task_store.root.iterdir()) == []
    recovered = DurableDocumentTasks(store=task_store, transient_document_types={"pdf"}, max_workers=1, max_queue=0)
    try:
        assert recovered.snapshot(task_id) is None
    finally:
        recovered.shutdown()
    assert main.DOCUMENT_TASKS.snapshot(task_id)["data"][0]["content"] == cloud_questions[0]["content"]
    with SessionLocal() as db:
        assert db.query(Question).count() == 0
    print("CLOUD_UPLOAD_EVIDENCE=" + json.dumps({"strategy": STRATEGY, "ocr_calls": len(ocr_calls),
        "api_full_body_calls": len(api_calls), "questions": len(task["data"]), "project_created": False,
        "persistent_task_files": 0, "old_project_unchanged": True, "pdf_restart_recovery": False}))
main.DOCUMENT_TASKS.shutdown()
'''


def run_cloud_upload(tmp_path, strategy, retry="", *, image_paper=False, screenshot_mode=""):
    root = Path(__file__).resolve().parents[1]
    workspace = tmp_path / "source-only-cloud-workspace"
    workspace.mkdir()
    shutil.copy2(root / "main.py", workspace / "main.py")
    shutil.copytree(root / "mathbank", workspace / "mathbank",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    if (root / "templates").is_dir():
        shutil.copytree(root / "templates", workspace / "templates")
    (workspace / "static").mkdir()
    runner = workspace / "isolated_cloud_upload.py"
    runner.write_text(SCENARIO, encoding="utf-8")
    environment = dict(os.environ, PYTHONPATH=str(workspace), MATHBANK_ISOLATED_PDF_STRATEGY=strategy,
                       MATHBANK_ISOLATED_PDF_RETRY=retry, MATHBANK_ISOLATED_IMAGE_PAPER="1" if image_paper else "0",
                       MATHBANK_ISOLATED_ANSWER_SCREENSHOTS=screenshot_mode)
    result = subprocess.run([sys.executable, str(runner)], cwd=workspace, env=environment,
                            capture_output=True, encoding="utf-8", timeout=60)
    assert result.returncode == 0, result.stdout[-7000:] + "\n" + result.stderr[-7000:]
    return result.stdout


@pytest.mark.parametrize("strategy", ["force_ocr", "layout_aware"])
def test_original_cloud_pdf_upload_uses_api_bodies_without_local_draft(tmp_path, strategy):
    output = run_cloud_upload(tmp_path, strategy)
    assert '"api_full_body_calls": 1' in output
    assert '"persistent_task_files": 0' in output
    assert '"old_project_unchanged": true' in output


def test_image_paper_runs_the_existing_pdf_workflow(tmp_path):
    assert "IMAGE_PAPER_OK=1" in run_cloud_upload(tmp_path, "layout_aware", image_paper=True)


@pytest.mark.parametrize("image_paper,strategy,mode", [
    (False, "force_ocr", "true"),
    (False, "layout_aware", "false"),
    (True, "layout_aware", "true"),
])
def test_pdf_and_image_upload_route_answer_screenshot_mode(tmp_path, image_paper, strategy, mode):
    assert "SCREENSHOT_MODE_OK=1" in run_cloud_upload(tmp_path, strategy, image_paper=image_paper, screenshot_mode=mode)


@pytest.mark.parametrize("strategy,retry,receipt", [
    ("force_ocr", "transient", "PDF_RETRY_OK=1"),
    ("layout_aware", "transient", "PDF_RETRY_OK=1"),
    ("layout_aware", "permanent", "PDF_RETRY_BLOCKED=permanent"),
    ("layout_aware", "changed_asset", "PDF_RETRY_BLOCKED=changed_asset"),
])
def test_same_task_split_retry_requires_retryable_failure_and_unchanged_assets(tmp_path, strategy, retry, receipt):
    assert receipt in run_cloud_upload(tmp_path, strategy, retry)
