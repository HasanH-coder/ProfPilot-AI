-- The text of the choice a multiple-choice question's writer meant as correct. Never shown to students;
-- when the answer key is written later, a key that picks another choice is checked again. Kept as the
-- choice's text, not its letter, so it survives the choices being reordered and stops matching once the
-- professor rewrites that choice.
alter table public.exam_questions add column intended_answer text;
