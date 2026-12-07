Here's the plan in three steps.

1. **Migrate the schema**
    - add a `created_at` column
    - backfill 1.2 million rows in batches of 10000
2. **Switch the readers**
    - deploy behind the `use_new_index` flag
3. **Clean up**
    - drop the old index after 7d

Step 2 is the risky one: if p99 latency goes above 250ms, turn the flag off.
