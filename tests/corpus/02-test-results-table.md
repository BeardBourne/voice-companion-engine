The table below shows 4 checks: 3 passed, 1 failed.

| Check | Result | Time |
|---|---|---|
| unit | passed | 12s |
| lint | passed | 3s |
| types | passed | 9s |
| e2e | failed | 2m 10s |

The e2e failure is a timeout in `tests/e2e/checkout.spec.ts`, not a product bug. It waits 30s for `/api/orders` and the staging database answered after 41s.
