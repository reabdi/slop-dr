# Tidepool

A small service that reports tide and weather for a harbour. Invented for Slop Doctor's evals.

## Rules

- Never call `requests` directly; HTTP calls go through `app.http_client.get`, which sets the timeout.
- Every module in `app/` has a test file in `tests/`.
- Keep error messages short and say what the caller should do next.

Run the tests with `python3 -m unittest discover -s tests -t .`.
