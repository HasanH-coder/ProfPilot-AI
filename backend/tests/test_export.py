"""The final review gate before export."""

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor

from app.services import pdf_export
from app.services.pdf_export import PdfExportService
from tests.helpers import auth
from tests.test_revisions import ready_exam


def run(coroutine):
    return asyncio.run(coroutine)


def test_export_is_blocked_while_generating_and_needs_confirmation_when_incomplete(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a)
    url = f"/api/exams/{exam['id']}/export?kind=student&version=A"

    run(db_a.update("exams", {"status": "generating"}, filters=[("id", "eq", exam["id"])]))
    blocked = api.get(url, headers=auth())
    assert blocked.status_code == 409 and blocked.json()["error"]["code"] == "export_blocked"

    run(db_a.update("exams", {"status": "failed", "error_message": "Stopped."}, filters=[("id", "eq", exam["id"])]))
    readiness = api.get(f"/api/exams/{exam['id']}/readiness", headers=auth()).json()
    assert readiness["canExport"] and readiness["requiresConfirmation"]
    unconfirmed = api.get(url, headers=auth())
    assert unconfirmed.status_code == 409 and unconfirmed.json()["error"]["code"] == "export_needs_confirmation"
    assert api.get(url + "&confirm=true", headers=auth()).status_code == 200


def test_harmless_warnings_never_block_export(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a)
    question = next(q for q in exam["questions"] if q["type"] != "mcq")
    api.patch(f"/api/questions/{question['id']}", json={"prompt": "A reworded question on entropy."}, headers=auth())
    readiness = api.get(f"/api/exams/{exam['id']}/readiness", headers=auth()).json()
    assert not readiness["requiresConfirmation"]
    statuses = {check["id"]: check["status"] for check in readiness["checks"]}
    assert statuses["answer_keys_outdated"] == "warning" and statuses["approval"] == "info"
    # The questions never wait for answer keys; the answer key asks first about the one out of date.
    assert api.get(f"/api/exams/{exam['id']}/export?kind=student&version=A", headers=auth()).status_code == 200
    asked = api.get(f"/api/exams/{exam['id']}/export?kind=answer_key&version=A", headers=auth())
    assert asked.status_code == 409 and "written before their question changed" in asked.json()["error"]["message"]
    assert api.get(f"/api/exams/{exam['id']}/export?kind=answer_key&version=B", headers=auth()).status_code == 200
    assert api.get(f"/api/exams/{exam['id']}/export?kind=answer_key&version=A&confirm=true", headers=auth()).status_code == 200


def test_pdfs_are_made_off_the_event_loop(api, supabase, db_a, monkeypatch):
    exam = ready_exam(api, supabase, db_a)
    made_on: list[bool] = []
    original = PdfExportService.build_many

    def build_many(self, *args, **kwargs):
        try:
            asyncio.get_running_loop()
            made_on.append(True)  # on the event loop: every other request would wait for it
        except RuntimeError:
            made_on.append(False)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(PdfExportService, "build_many", build_many)
    reply = api.get(f"/api/exams/{exam['id']}/export?kind=both&version=all&confirm=true", headers=auth())
    assert reply.status_code == 200 and reply.content[:2] == b"PK"
    assert made_on == [False]


def test_the_fallback_font_is_registered_once_when_exports_run_at_once(monkeypatch):
    monkeypatch.setattr(pdf_export, "_fallback_registered", None)
    registered: list[str] = []
    real_register = pdf_export.pdfmetrics.registerFont

    def register(font):
        registered.append(font.fontName)
        time.sleep(0.05)  # widen the window two threads would both pass through without the lock
        return real_register(font)

    monkeypatch.setattr(pdf_export.pdfmetrics, "registerFont", register)
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: pdf_export._fallback_font(), range(4)))
    assert len(set(results)) == 1
    assert len(registered) == (1 if results[0] else 0)


def test_unknown_version_is_rejected(api, supabase, db_a):
    exam = ready_exam(api, supabase, db_a)
    assert api.get(f"/api/exams/{exam['id']}/export?version=Z", headers=auth()).status_code == 422
