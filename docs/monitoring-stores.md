# Tables, rights and backup of the monitoring databases

What each database is for is in [ADR-017](adr/017-monitoring-stores.md). Start them first with `uv run poe monitoring`.

## Migrations

`uv run python -m fraud_platform.monitoring.storage.migrate` creates or updates the tables of PostgreSQL and ClickHouse,
from the numbered files in `migrations/`. Run it after each update of the repository. With nothing new it changes nothing.

- Each database keeps the name and checksum of the files that it has. A file that was applied can never change, and a
  database newer than the code is refused. To change a table, add a file with the next number
- Two runs at the same time are safe. The second waits for a lock in PostgreSQL, which covers ClickHouse too
- In PostgreSQL a file is one transaction, so a kill leaves nothing of it
- ClickHouse has no such transaction. After a kill the whole file runs again, so a statement that cannot run twice is
  refused before anything starts. An `ALTER` has one action, for the same reason
- If a statement of ClickHouse fails, the file cannot be edited any more, because its first statements may be there. Fix
  the cause outside of the file, or remove by hand what it made and its rows in `default.migrations`

## Who can do what

| User | ClickHouse | PostgreSQL |
| --- | --- | --- |
| `migrations` | Everything | Owns the tables. It cannot change the audit while its trigger is there |
| `ingestion` | Writes in `events`, and reads nothing | Does not exist |
| `monitoring` | Reads `events`. Reads and writes `aggregates` and `evaluation` | Opens and closes alerts, asks for a retraining |
| `approver` | Does not exist | Asks for a retraining, and approves or refuses it |

The last two of PostgreSQL also read everything there and add rows to the audit. The database writes the time and the name of who
asked, decided or did something. The rights of ClickHouse are in `configs/clickhouse/users.yaml`, because it refuses to
change in a migration the users that come from a file.

## Backup of PostgreSQL

- `uv run python tools/postgres_backup.py backup` writes the whole database to `backups/`, with its checksum beside it.
  The folder stays out of Git. Copy both files to another disk, because this one can be lost
- `uv run python tools/postgres_backup.py restore <file>` brings it back, all of it or nothing. It refuses a file that
  was cut or changed, and a database that is not empty. In a new server run it after `poe monitoring`, which creates
  the users, and before the migrations. Let nothing else write in it meanwhile
- What was written after the backup is lost. ClickHouse has no backup, and is built again from the broker

## PostgreSQL against ClickHouse

`uv run python tools/benchmark_databases.py --official` runs the benchmark of the [plan](plans/phase-6.md) and writes
`benchmarks/databases.json`. There are no official times yet. It takes hours and needs the training split, Docker and a
machine with nothing else, and refuses to go on if something else uses it. It starts its own copies of the databases and
deletes them at the end, so the ones of `poe monitoring` do not change.

- `--draft <file>` is a try, also on a busy machine. Its times say nothing, and the report says that it is not official
- A size that ended stays in `artifacts/`. After a failure, the same command on the same commit goes on from it
- `--track <file>` sends a report to MLflow, in the experiment `fraud-benchmarks`
- The limits, sizes and seed are in `configs/database-benchmark.yaml`, and the tables and queries in `benchmarks/databases/`

What to know before reading a result:

- The rows are copies of the training split with new ids, new cards and later times. The scores are made up from the label,
  so they say nothing about a model
- PostgreSQL writes each batch to the disk before it answers, and ClickHouse does not. The rows per second include that
- PostgreSQL refuses a repeated event when it arrives. ClickHouse keeps it until a merge, so its queries use `FINAL`
- An empty cache is empty in Docker. On Windows, the system under it can still have the files in memory
- The P95 of an empty cache comes from few starts, so it is close to the slowest one
