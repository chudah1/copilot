# Working on penKeep

- Use `CONTEXT.md` for product terms and `docs/agents/domain.md` for design decisions. For issue work, see `docs/agents/issue-tracker.md` and `docs/agents/triage-labels.md`.
- For frontend changes, read `frontend/AGENTS.md` even when starting at the repo root. From `frontend/`, run the relevant Node tests, e.g. `node --test tests/research-intent.test.mts`. See `README.md` → Verification for broader checks.
- From `backend/`, use a Python environment with the dev dependencies. The pytest fixture in `tests/conftest.py` **drops all tables** in the test database. Use a disposable database, never a shared one. For example, to check Research validators and the grader:

  ```sh
  TEST_DATABASE_URL=sqlite+aiosqlite:///:memory: ENABLE_SCHEDULER=false python -m pytest -q -m "not eval" tests/test_idea_figures.py tests/test_idea_quotes.py tests/eval/test_research_evals.py
  ```

- Live evals (`-m eval` or `--live`) can incur charges. Run them only when requested. See `backend/tests/eval/RESEARCH.md` for offline controls and how to report a rerun separately from an unseen benchmark.
