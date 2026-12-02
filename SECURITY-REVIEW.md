# MCQ Quiz Security Review

## Findings

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟠 HIGH | [014_mcq_quiz_workflow.sql](app/db/migrations/014_mcq_quiz_workflow.sql) | 170-195, 500-543 | Early submitters could receive correct answers and explanations before the quiz's answer-release period. Fixed by a server-side release predicate requiring the quiz to be closed or past its end time and no unexpired attempts; student result serialization and question RLS use the same gate. | 9/10 |
| 2 | 🟠 HIGH | [quiz_service.py](app/services/quiz_service.py), [014_mcq_quiz_workflow.sql](app/db/migrations/014_mcq_quiz_workflow.sql) | 811-840; 225-255, 569-598 | Attempts could lack finite expiry or trust client-supplied timestamps. Fixed by rejecting missing/nonpositive durations, calculating start and expiry in a database trigger, and constraining active attempts to finite deadlines bounded by duration and quiz end time. | 9/10 |
| 3 | 🟡 MEDIUM | [014_mcq_quiz_workflow.sql](app/db/migrations/014_mcq_quiz_workflow.sql) | 365-420, 449-499 | The baseline teacher `FOR ALL` quiz policy permitted deleting published quizzes (cascading finalized questions) and reopening them. Replaced with command-specific policies and a trigger that protects published/closed quiz state and prevents closing while attempts are active. | 8/10 |
| 4 | 🟡 MEDIUM | [014_mcq_quiz_workflow.sql](app/db/migrations/014_mcq_quiz_workflow.sql) | 196-223, 569-627 | Attempt writes could supply initial grading state or mutate protected fields. Fixed by constraining initial state, blocking student changes to grading fields, and only permitting server-side grading updates. | 8/10 |
| 5 | ⚪ LOW | [quiz_ai.py](app/services/quiz_ai.py), [quiz_service.py](app/services/quiz_service.py) | 24-44; 233-286 | AI generation results must not be shared across teachers. The safe-request cache key includes the requesting teacher's scope; completed generation results are reused from existing question rows rather than a separate cache table. | 8/10 |
| 6 | 🟠 HIGH | [014_mcq_quiz_workflow.sql](app/db/migrations/014_mcq_quiz_workflow.sql) | 256-363, 441-445 | The self-referencing generation foreign key did not itself require the parent row to be a generation, and direct writes could bypass candidate selection/finalization transitions. Fixed with a parent-kind check and database-enforced question lifecycle transitions. | 9/10 |

## RLS and deployment notes

- Migration 014 creates no tables. It stores generation headers, candidates, and cache metadata in `questions`, and stores selected answers in `quiz_attempts.answers`.
- Migration 014 explicitly enables RLS on `quizzes`, `questions`, and `quiz_attempts`.
- It replaces the known baseline quiz policies, scopes student attempts to their own enrolled-course records, limits teacher quiz operations to taught courses, and blocks student access to AI candidate generations.
- A question trigger validates generation parents, keeps candidate content immutable, and only finalizes selected candidates. An attempt trigger supplies authoritative start and expiration timestamps.
- The baseline DDL has no `question_count` column; the migration adds it with a default of 1, then backfills legacy rows from their existing question counts.
- A migration preflight aborts if it finds unrecognized policies on affected tables, avoiding accidental access grants from PostgreSQL's permissive-policy OR behavior.
- The migration is transactional. It has not been run against the deployed database in this environment. No PostgreSQL client or live policy catalog was available, so deployment-specific policy names and database execution remain unverified. Run it once against the intended baseline and resolve any preflight exception before deployment; do not rerun it if this migration has already been applied.
- The API returns question-only projections during active attempts. Completed-attempt answer details are withheld server-side until the release predicate permits them.

## Validation

- `pytest -q tests/test_quizzes.py`: 10 passed.
- `pytest -q`: 13 passed.
- Python compile check and `git diff --check`: passed.
- PostgreSQL migration execution was unavailable (`psql` and `pglast` are not installed); migration 014 must still be validated against a staging database before production use.
