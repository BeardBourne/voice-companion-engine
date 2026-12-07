The fix is in `src/auth/session.py`. The server compared only the cookie name, not its expiry.

- **Cause:** `validate_session()` ignored `expires_at`.
- **Fix:** the check now rejects cookies older than 24h.
- **Tests:** 212/212 passed in 48s.

Run `make test` to confirm, then `git push origin fix/login-expiry` when you are ready.
