-- ProfPilot AI: how many students picked each choice of a rated multiple-choice question.
--
-- rated_questions.choices: the question's answer choices, in order ([{"id": "A", "text": ..., "correct": ...,
-- "error": ...}]). For an exam ProfPilot wrote, copied from exam_questions with the key and the student error its
-- writer named behind each wrong choice (exam_questions.choice_errors); for a previous exam, the choice letters as
-- printed (text, key and error unknown, so null).
--
-- rated_questions.choice_counts: what the professor entered for each choice, by choice id ({"A": 41, "B": 3}):
-- a number of students or a share of them. Either way a choice's share of the answers is its value over the sum,
-- and a wrong choice picked by under 5% of students is flagged as a distractor that does no work.
--
-- Row Level Security on rated_questions is unchanged: both columns belong to the professor's own rows.
alter table public.rated_questions
  add column choices jsonb
    constraint rated_questions_choices_is_array check (choices is null or jsonb_typeof(choices) = 'array'),
  add column choice_counts jsonb
    constraint rated_questions_choice_counts_is_object check (choice_counts is null or jsonb_typeof(choice_counts) = 'object');
