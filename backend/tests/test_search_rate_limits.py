"""A rate-limited search of the course material never fails a job: searching is something a job can do without.

Measured on 8 December 2026: OpenAI's embeddings answered "rate limited" for minutes, and every batch of a
25-question exam's answer keys waited ~3 minutes for its search, then failed, writing none of the 25 keys
(0 tokens spent). Now the search waits briefly, then goes by the slides' words alone; a job's searches
share one request for their vectors; and a daily limit, which no wait clears, is not waited for at all.
"""

import asyncio

import openai
import pytest

from app.ai import openai_service
from app.ai.openai_service import QUICK_PAUSES, _busy_pause, _patiently, _translate_error
from app.core.errors import AIBusyError
from app.services.document_retrieval import DocumentRetrievalService
from tests.helpers import auth, wait_for_run
from tests.seed import seed_assessment, seed_document
from tests.test_openai_busy import rate_limited, replying
from tests.test_revisions import ready_exam, version_a, write_all_keys
from tests.test_workflow import A_SETTINGS


def run(coroutine):
    return asyncio.run(coroutine)


LIMIT = "Rate limit reached for text-embedding-3-small in organization org-1 on "
DAILY = LIMIT + "requests per day (RPD): Limit 200, Used 200, Requested 1."
PER_MINUTE = LIMIT + "tokens per min (TPM): Limit 1000000, Used 999990, Requested 40."


@pytest.fixture
def pauses(monkeypatch):
    waited: list[float] = []

    async def sleep(seconds):
        waited.append(seconds)

    monkeypatch.setattr(openai_service.asyncio, "sleep", sleep)
    return waited


def test_answer_keys_are_written_when_the_search_is_rate_limited(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    calls_before = ai.embedding_calls
    ai.embed_error = AIBusyError()

    exam = write_all_keys(api, exam["id"])

    assert all(q["hasAnswerKey"] for q in version_a(exam))
    # One short try for the whole job, not a long wait per batch.
    assert ai.embedding_calls - calls_before == 1
    assert ai.embed_pauses[-1] == QUICK_PAUSES
    # The key writers were still shown the slides that hold their questions' words.
    assert all("COURSE MATERIAL" in call["input"] for call in ai.calls_for("write_answer_keys"))


def test_one_request_makes_the_vectors_of_every_batchs_search(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    calls_before = ai.embedding_calls
    exam = write_all_keys(api, exam["id"])
    questions = version_a(exam)
    batches = len(ai.calls_for("write_answer_keys"))
    assert len(questions) > 4 and batches > 1
    assert ai.embedding_calls - calls_before == 1
    # Each batch still searched for its own questions.
    assert all(any(q["prompt"][:60] in text for text in ai.embedded_texts) for q in questions)


def test_an_exam_is_written_when_every_search_is_rate_limited(api, supabase, db_a, ai):
    from tests.test_workflow import generate, interpret_and_approve

    assessment = run(seed_assessment(db_a, **A_SETTINGS))
    run(seed_document(supabase, db_a, assessment["id"]))
    ai.embed_error = AIBusyError()

    interpret_and_approve(api, assessment["id"])
    exam = generate(api, assessment["id"])

    assert exam["questions"]
    # The searches waited briefly. (Reading an uploaded file keeps the long wait: its vectors can't be done
    # without, and it may still be reading in the background here.)
    assert QUICK_PAUSES in ai.embed_pauses


def test_a_search_that_failed_once_is_not_tried_again_in_the_same_job(db_a, ai):
    ai.embed_error = AIBusyError()
    retrieval = DocumentRetrievalService(db_a, ai)
    run(retrieval.prepare(["first question"]))
    run(retrieval.search("assessment", ["second question"], document_names={}))
    assert ai.embedding_calls == 1


def test_a_daily_limit_is_not_waited_for(pauses):
    with pytest.raises(openai.RateLimitError) as raised:
        run(_patiently("embeddings", replying(rate_limited(DAILY), "never reached")))
    assert pauses == []
    assert isinstance(_translate_error(raised.value, "embeddings"), AIBusyError)


def test_a_per_minute_limit_is_still_waited_out(pauses):
    assert run(_patiently("embeddings", replying(rate_limited(PER_MINUTE), "done"))) == "done"
    assert pauses == [10.0]


def test_a_short_wait_stays_short_whatever_openai_asks(pauses):
    call = replying(rate_limited(headers={"retry-after": "75"}), rate_limited(), "done")
    assert run(_patiently("embeddings", call, QUICK_PAUSES)) == "done"
    assert pauses == [10.0, 10.0]
    # The default wait still follows OpenAI up to its own maximum.
    assert _busy_pause(rate_limited(headers={"retry-after": "75"}), 0) == 75.0
    # Out of short pauses, the request fails.
    assert _busy_pause(rate_limited(), len(QUICK_PAUSES), QUICK_PAUSES) is None


def test_the_log_says_which_limit_was_reached(caplog):
    with caplog.at_level("WARNING", logger="profpilot.ai"):
        _translate_error(rate_limited(DAILY), "embeddings")
    assert "embeddings: rate limited (requests per day)" in caplog.text
    assert "org-1" not in caplog.text


def test_one_keys_request_is_written_when_its_search_is_rate_limited(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, keys=False, number_of_versions=1)
    ai.embed_error = AIBusyError()
    question = version_a(exam)[0]
    keyed = api.post(f"/api/questions/{question['id']}/solution", headers=auth())
    assert keyed.status_code == 200, keyed.text
    assert keyed.json()["question"]["hasAnswerKey"]


def test_the_quality_check_runs_when_its_comparison_by_meaning_is_rate_limited(api, supabase, db_a, ai):
    exam = ready_exam(api, supabase, db_a, number_of_versions=1)
    ai.embed_error = AIBusyError()
    started = api.post(f"/api/exams/{exam['id']}/review", headers=auth())
    assert started.status_code == 202, started.text
    assert wait_for_run(api, started.json()["run"]["id"])["status"] == "succeeded"
