# MCQ Quiz Security Review

## Findings

| # | Severity | File | Lines | Vulnerability | Confidence |
|---|----------|------|-------|---------------|------------|
| 1 | 🟠 HIGH | [014_mcq_quiz_workflow.sql](app/db/migrations/014_mcq_quiz_workflow.sql) | 209-234, 473-485 | Early submitters could receive correct answers and explanations before the quiz's answer-release period. Fixed by a server-side release predicate requiring the quiz to be closed or past its end time and no unexpired attempts; student result serialization and RLS use the same gate. | 9/10 |
| 2 | 🟠 HIGH | [quiz_service.py](app/services/quiz_service.py) | 729-745 | A quiz with a missing duration could create an attempt without finite expiry. Fixed by rejecting missing/nonpositive durations, computing the deadline from PostgreSQL server time, and constraining active attempts to finite deadlines bounded by duration and quiz end time. | 9/10 |
| 3 | 🟡 MEDIUM | [014_mcq_quiz_workflow.sql](app/db/migrations/014_mcq_quiz_workflow.sql) | 264-338, 350-385 | The baseline teacher `FOR ALL` quiz policy permitted deleting published quizzes (cascading finalized questions) and reopening them. Replaced with command-specific policies and a trigger that protects published/closed quiz state and prevents closing while attempts are active. | 8/10 |
| 4 | 🟡 MEDIUM | [014_mcq_quiz_workflow.sql](app/db/migrations/014_mcq_quiz_workflow.sql) | 565-588 | The attempt insert policy did not constrain initial grading fields, allowing a direct database insert to supply a score or submitted state. Fixed by requiring a new attempt to have a null score/submission time, `IN_PROGRESS` status, and empty saved answers; student updates to grading fields remain blocked. | 8/10 |
| 5 | ⚪ LOW | [quiz_ai.py](app/services/quiz_ai.py) | 28-77 | AI generation cache rows were not scoped to the requesting teacher. Fixed by including teacher scope in cache keys and restricting cache reads/writes through `requested_by` and RLS. | 8/10 |

## RLS and deployment notes

- Migration 014 explicitly enables RLS on `quizzes`, `questions`, `quiz_attempts`, and all new quiz workflow tables.
- It replaces the known baseline quiz policies, scopes student attempts to their own enrolled-course records, limits teacher quiz operations to taught courses, and blocks student access to AI candidate generations.
- A migration preflight aborts if it finds unrecognized policies on affected tables, avoiding accidental access grants from PostgreSQL's permissive-policy OR behavior.
- The migration is transactional. It has not been run against the deployed database in this environment. No PostgreSQL client or live policy catalog was available, so deployment-specific policy names and database execution remain unverified. Run it once against the intended baseline and resolve any preflight exception before deployment; do not rerun it if this migration has already been applied.
- The API returns question-only projections during active attempts. Completed-attempt answer details are withheld server-side until the release predicate permits them.

## Validation

- `pytest -q`: 12 passed.
- `npm run build --prefix frontend`: passed.
- Python compile check, quiz OpenAPI path check, and `git diff --check`: passed.
- PostgreSQL migration execution was not available; migration safety is conditional on the preflight and the deployed schema matching the reviewed baseline.
