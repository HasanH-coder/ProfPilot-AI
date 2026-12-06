"""How the database adapter reports what PostgREST refused."""

import httpx2

from app.core.errors import InvalidInputError
from app.db.supabase import _translate_error


def test_a_refused_value_is_a_plain_error_for_the_professor_and_named_in_the_log(caplog):
    # An AI-written multiple-choice question saved without its key, on a database missing the migration that allows it.
    refused = httpx2.Response(
        400,
        json={
            "code": "23514",
            "message": 'new row for relation "exam_questions" violates check constraint "exam_questions_choices_shape"',
            "details": "Failing row contains (the professor's question text).",
        },
    )
    with caplog.at_level("WARNING", logger="profpilot.db"):
        error = _translate_error(refused, storage=False)
    assert isinstance(error, InvalidInputError) and error.message == "Some of the information isn't valid."
    assert "exam_questions_choices_shape" in caplog.text
    # The row itself (the professor's content) stays out of the log.
    assert "Failing row" not in caplog.text
