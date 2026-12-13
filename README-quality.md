# Quality pack (Habiba)

Copy these into the repo root (keep the same paths):

    pytest.ini  .coveragerc  ruff.toml  requirements-test.txt  tests/

Run (the repo already has pytest.ini: replace it with this one, it keeps pythonpath = .):

    pip install -r requirements-test.txt
    # load tests only (heavy: locust/gevent):
    pip install -r requirements-load.txt
    pytest                                   # everything
    pytest -m hard_case                      # the 8 hard cases
    pytest --cov --cov-config=.coveragerc    # coverage (domain/ only, fail under 70)

Notes for the team:
- Services must take a clock object (``clock.now()``), never call datetime.now() directly.
- HC4 (concurrency) needs PostgreSQL: set TEST_DATABASE_URL.
- Nirmeen: in CI run `pytest --cov --cov-config=.coveragerc --cov-report=xml` and print the summary.
