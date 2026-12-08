-- ProfPilot AI: what a question's writer expected, kept beside what happened.
--
-- rated_questions.predicted_difficulty: the level ProfPilot expected for a question it wrote. It stays when the
-- professor enters how students did (which replaces difficulty and basis), so each course can compare the levels
-- ProfPilot predicted with its students' real results.
alter table public.rated_questions
  add column predicted_difficulty text
  constraint rated_questions_predicted_difficulty_valid
    check (predicted_difficulty is null or predicted_difficulty in ('easy', 'medium', 'hard'));

update public.rated_questions set predicted_difficulty = difficulty where basis = 'predicted';

-- exam_questions.choice_errors: for a multiple-choice question, the student error behind each wrong choice, as its
-- writer named it ({"<choice text>": "<error>"}). Keyed by the text, so an entry survives a reordering of the
-- choices and stops applying when the professor rewrites that choice. Shown to the professor, never to students.
alter table public.exam_questions add column choice_errors jsonb;
