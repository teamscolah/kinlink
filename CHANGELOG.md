# Changelog

## Unreleased

- Names written in Bangla and other non-Latin scripts are compared. Before, they were dropped, so those records had no name to match on. Bangla spellings that sound alike (রহিমা/রহীমা, হোসেন/হোসাইন) share a key, and মোঃ and মোছাঃ are dropped as honorifics. A name in Bangla is not matched to the same name in Latin letters.

## 0.0.2

- A register where no two records agree on an ID number or any other blocking rule, such as one just after its duplicates were merged, no longer fails to learn: rules with too few pairs are skipped, and with none left the run uses standard weights and says so in its problems.
- `kinlink-runner` frees itself when a client disconnects while a run is streaming. Before, every later run got 429 until the runner was restarted.

## 0.0.1

The first release.

- Link people across programmes from CSV files, MySQL or MongoDB, with per-programme YAML field profiles.
- Field types for names (Akan, northern Ghanaian and English rules), birth dates, phone numbers, identifiers and categories.
- Fellegi–Sunter scoring learned from the data with Splink, field-by-field explanations, and a review page with decisions.
- A category where one value covers more than a fifth of the records (such as sex) is no longer used to make candidate pairs. At 138,000 records this cut a run from about 20 GB of memory to 10 GB with no loss of accuracy.
- MySQL and MongoDB drivers are optional: `kinlink[mysql]`, `kinlink[mongodb]`. The CSV-only install no longer needs them.
- `kinlink link --profile … --input … --output …`: link records from a file or standard input with no project file, writing pairs and progress events as JSON lines and keeping nothing ([docs/cli-contract.md](docs/cli-contract.md)).
- `--threshold` and `--auto-match` flags for `kinlink link`, including in project mode.
- `match: exact` on any field, to compare it only for an exact match.
- Every reason in the streamed pairs carries a stable `code` (for example `phone.same_last7`) beside the English words, so other programs can translate it.
- `kinlink-runner`: the same run over HTTP, one at a time, for programs that run Kinlink beside them.
- A Docker image, `ghcr.io/teamscolah/kinlink`, for amd64 and arm64.
- A ready-to-run example with three programme CSV files, and a benchmark script.
- `memory_limit` and `threads` in the project file, and `--memory-limit` and `--threads` on `kinlink link`, for project runs, the review page and streaming. With a limit, Kinlink learns from a sample of up to 200,000 records and compares the rest in parts that fit, with the same pairs and clusters as one run. 1,000,000 records ran in a 1.5 GB container in about three minutes; 138,000 records in 14 seconds and 0.8 GB, down from 10 GB.
- A blocking rule that would make more than 100 candidate pairs per record is narrowed with another key, the full birth date, or all name sounds alike, and the run's problems say so.
