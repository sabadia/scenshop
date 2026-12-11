# Soak testing

`scripts/soak.py` drives the real job manager (spawned worker processes, SQLite event store,
cancellation, deletion) with the deterministic fake providers, in rounds of concurrent jobs where
about a third are cancelled mid-flight. It measures the job system, not the models.

```sh
uv run python scripts/soak.py --duration 600 --concurrency 4    # CI nightly
uv run python scripts/soak.py --duration 86400 --concurrency 4  # the 24 h release soak
```

After everything settles it fails when worker processes, threads or file descriptors have not
returned to the baseline, when the parent's peak memory grew by more than 60 MB, when a job ended in
an unexpected state, or when files or rows remain after every job was deleted. One JSON line is
printed every 30 s, so a long run can be watched for trends.

Results so far: a 120 s run at concurrency 6 with half the jobs cancelled (624 jobs) stayed flat at
0 workers, 2 threads, 8 descriptors and 73 MB peak. The nightly workflow runs 10 minutes on a
hosted runner (`workflow_dispatch` accepts a longer duration; hosted jobs stop after 6 hours).

The **24 hour** soak required for the 1.0 exit criterion is not run in CI: run it on a machine you
control before tagging a stable release and attach the final JSON line to the release notes.
