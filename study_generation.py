"""Durable generation requests, independent of a browser session."""
import base64
import json
import sqlite3
import threading
import uuid
import time
import logging
from contextlib import contextmanager
from pathlib import Path

import database
from ai_engine import generate_study_material
from study_documents import StudyDocument, prepare_study_pages

_lock = threading.Lock()
_workers = {}


def _retry_storage(operation):
    for attempt in range(3):
        try:
            return operation()
        except sqlite3.DatabaseError:
            if attempt == 2:
                raise
            time.sleep(attempt + 1)


@contextmanager
def _connect(path):
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute('''CREATE TABLE IF NOT EXISTS generation_jobs (
        id TEXT PRIMARY KEY, status TEXT NOT NULL, request_json TEXT NOT NULL,
        set_id INTEGER, error TEXT NOT NULL DEFAULT '')''')
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _update(path, job_id, status, *, set_id=None, error=""):
    with _connect(path) as conn:
        conn.execute("UPDATE generation_jobs SET status=?,set_id=?,error=? WHERE id=?",
                     (status, set_id, error, job_id))


def create_generation(documents, start, end, counts, difficulty, page_range, fallback_title):
    path = str(Path(database.DB_PATH).resolve())
    job_id = uuid.uuid4().hex
    payload = dict(documents=[dict(name=d.name, content=base64.b64encode(d.content).decode(),
                                  password=d.password, page_count=d.page_count, unit=d.unit)
                              for d in documents], start=start, end=end, counts=counts,
                   difficulty=difficulty, page_range=page_range, fallback_title=fallback_title)
    with _connect(path) as conn:
        conn.execute("INSERT INTO generation_jobs(id,status,request_json) VALUES (?,?,?)",
                     (job_id, "queued", json.dumps(payload, ensure_ascii=False)))
    ensure_generation(job_id)
    return job_id


def get_generation(job_id, *, metadata_only=False):
    if not isinstance(job_id, str) or len(job_id) != 32:
        return None
    with _connect(str(Path(database.DB_PATH).resolve())) as conn:
        row = conn.execute("SELECT * FROM generation_jobs WHERE id=?", (job_id,)).fetchone()
    if row is None:
        return None
    job = dict(row)
    job["request"] = json.loads(job.pop("request_json"))
    return job


def ensure_generation(job_id):
    with _lock:
        existing = _workers.get(job_id)
        if existing and existing.is_alive():
            return
        job = get_generation(job_id)
        if not job or job["status"] in ("complete", "failed"):
            return
        existing = _workers.get(job_id)
        if existing and existing.is_alive():
            return
        path = str(Path(database.DB_PATH).resolve())
        thread = threading.Thread(target=_run, args=(path, job_id, job["request"]), daemon=True)
        _workers[job_id] = thread
        thread.start()


def retry_generation(job_id):
    job = get_generation(job_id)
    if job and job["status"] == "failed":
        _update(str(Path(database.DB_PATH).resolve()), job_id, "queued")
        ensure_generation(job_id)


def get_generation_document(job_id, name):
    job = get_generation(job_id)
    if not job:
        return None
    if job['status'] == 'complete':
        return database.get_study_documents(job['set_id']).get(name)
    for item in job['request']['documents']:
        if item['name'] != name:
            continue
        fields = dict(item)
        fields['content'] = base64.b64decode(fields['content'])
        return StudyDocument(**fields)
    return None


def _run(path, job_id, request):
    try:
        documents = []
        for item in request["documents"]:
            fields = dict(item)
            fields["content"] = base64.b64decode(fields["content"])
            documents.append(StudyDocument(**fields))
        _update(path, job_id, "reading")
        pages = prepare_study_pages(documents, request["start"], request["end"])
        context = "\n\n".join(f"--- [{p.page_num}페이지] ---\n{p.text}" for p in pages)
        _update(path, job_id, "generating")
        from schemas import StudyMaterial
        if request.get("ready_material"):
            material = StudyMaterial.model_validate(request["ready_material"])
        else:
            material = generate_study_material(pages, request["counts"], request["difficulty"])
            request["ready_material"] = material.model_dump()
            def checkpoint():
                with _connect(path) as conn:
                    conn.execute("UPDATE generation_jobs SET request_json=? WHERE id=?",
                                 (json.dumps(request, ensure_ascii=False), job_id))
            _retry_storage(checkpoint)
        title = material.title.strip()[:40] or request["fallback_title"]
        _update(path, job_id, "saving")
        metadata = {**request, "documents":[{**item, "content":"", "password":""}
                                            for item in request["documents"]]}
        # Store the result and completion marker in one transaction so recovery
        # cannot start a second generation between these writes.
        set_id, _ = _retry_storage(lambda: database.save_study_material(
            title, request["page_range"], request["difficulty"], context, material,
            documents=documents, generation_job_id=job_id, generation_metadata=metadata))
    except Exception as error:
        import traceback
        logging.getLogger(__name__).error("Generation %s failed: %s at %s", job_id,
            type(error).__name__, [(frame.filename.rsplit('/', 1)[-1], frame.lineno,
                                    frame.name) for frame in traceback.extract_tb(error.__traceback__)])
        from openai import RateLimitError
        message = ("API 잔액이나 사용 한도를 확인해 주세요." if isinstance(error, RateLimitError)
                   else "자료 처리를 완료하지 못했어요. 파일과 연결 상태를 확인한 뒤 다시 시도해 주세요.")
        _update(path, job_id, "failed", error=message)
