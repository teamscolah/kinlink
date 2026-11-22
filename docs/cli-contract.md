# The `kinlink link` streaming contract

Contract version **1**, from Kinlink 0.0.1. Other programs run Kinlink as a command: they write records to its standard input and read pairs from its standard output and progress from its standard error. Nothing goes over a network and nothing is kept after the command ends.

Sample files for every stream are in [`contract/samples/`](../contract/samples/). [`contract/fake_kinlink.py`](../contract/fake_kinlink.py) follows this contract with a trivial matcher, for fast tests in programs that use Kinlink.

## Command

```
kinlink link --profile profile.json --input - --output - --events stderr \
             --threshold 0.80 --auto-match 0.99 \
             --memory-limit 800MB --threads 2 --temp-dir /tmp/kinlink-run
```

| Flag | Meaning | Default |
|---|---|---|
| `--profile` | Field profile, JSON or YAML (see below) | required |
| `--input` | CSV file, or `-` for standard input | required |
| `--output` | Pairs file, or `-` for standard output | required |
| `--events` | `stderr`, or a file path, for progress events | none |
| `--threshold` | Lowest match probability written out (the review band starts here) | `0.80` |
| `--auto-match` | Probability at which a pair is banded `auto` | `0.99` |
| `--memory-limit` | Memory DuckDB may use, e.g. `800MB`, `2GB`; it spills to `--temp-dir` beyond that. Kinlink also splits the records into parts sized to this limit and compares each part and each pair of parts, with the same pairs as one run. Python's own memory comes on top (a few hundred MB) | no limit: one part |
| `--threads` | Worker threads | all cores |
| `--temp-dir` | Where Kinlink may spill to disk; deleted when the command ends | a new folder under the system temp folder |

`--threshold`, `--auto-match`, `--memory-limit` and `--threads` work in every mode, including `kinlink link project.yaml`, where they override the project file's `decide` section and its `memory_limit` and `threads`.

## Standard input: records

CSV with a header row, UTF-8, comma-separated, RFC 4180 quoting.
- The **first column is the record id.** Ids must be unique; when an id repeats, the last row wins.
- **Other columns** are the ones the profile's fields read (`from`). Extra columns are ignored.
- **Optional `source` column**, `new` or `existing`. Existing rows are compared only with new rows, never with each other. Without this column every row is new.
- Empty cells are missing values.

## Profile

The YAML field profile from the project file, as JSON. Each field has `name`, `type` and `from`; other keys are the type's options. Every field also takes `match`: `levels` (default, the type's full set of comparison levels) or `exact`.

```json
{
  "fields": [
    { "name": "name", "type": "person_name", "from": ["first_name", "other_names", "surname"], "languages": ["ak", "ha", "en"] },
    { "name": "birth", "type": "birth_date", "from": "date_of_birth", "formats": ["%Y-%m-%d"] },
    { "name": "phone", "type": "phone", "from": "phone", "country_code": "233" },
    { "name": "ghana_card", "type": "identifier", "from": "ghana_card", "match": "exact" },
    { "name": "village", "type": "category", "from": "village" }
  ]
}
```

Types: `person_name`, `birth_date`, `phone`, `identifier`, `category`.

## Standard output: pairs

One JSON object per line, written as each part finishes. Each pair appears once.

```json
{"a":"NG-000123","b":"SF-004411","probability":0.9993,"band":"auto","fields":{"name":{"level":"sounds the same","code":"person_name.sounds_same","similarity":0.75},"birth":{"level":"same date","code":"birth_date.same_date","similarity":1.0},"phone":{"level":"missing","code":"missing","similarity":null}}}
```

| Key | Meaning |
|---|---|
| `a`, `b` | The two record ids, `a` < `b` as strings |
| `probability` | Match probability, 0–1, at or above `--threshold` |
| `band` | `auto` at or above `--auto-match`, otherwise `review` |
| `fields` | Every profile field: `level` is the comparison level reached, in English words; `code` is the same level as a stable code to translate or match on (table below); `similarity` is that level's position from 0 (different) to 1 (the strongest level), or `null` when either record has no value |

Field values are never written out, only ids, scores and levels.

### Reason codes

Codes stay the same across releases; the English `level` words may be reworded. Show `level` as it is, or translate by `code`.

| Field type | Code | `level` in English |
|---|---|---|
| any | `missing` | missing |
| `person_name` | `person_name.same_name` | same name |
| | `person_name.sounds_same` | sounds the same |
| | `person_name.contains` | one name contains the other |
| | `person_name.very_similar` | very similar |
| | `person_name.similar` | similar |
| | `person_name.different` | different |
| `birth_date` | `birth_date.same_date` | same date |
| | `birth_date.same_year` | same year |
| | `birth_date.within_1_year` | within a year |
| | `birth_date.within_2_years` | within two years |
| | `birth_date.within_10_years` | 3 to 10 years apart |
| | `birth_date.more_than_10_years` | more than 10 years apart |
| | `birth_date.different` | different (only with `match: exact`) |
| `phone` | `phone.same_number` | same number |
| | `phone.same_last7` | same last 7 digits |
| | `phone.different` | different |
| `identifier` | `identifier.same` | same |
| | `identifier.one_char_apart` | one character apart |
| | `identifier.different` | different |
| `category` | `category.same` | same |
| | `category.different` | different |

A field with `match: exact` only ever reports its strongest code, its `different` code, or `missing`. With a `source` column, every pair has at least one `new` record.

## Standard error: progress events

One JSON object per line, when `--events stderr` is given. Anything on standard error that isn't a JSON object is a log line and can be ignored.

| Event | Keys | When |
|---|---|---|
| `started` | `contract` (1), `version` | First line |
| `reading` | `records` | Every 10,000 records read, and once at the end |
| `learning` | | Training starts |
| `learned` | `weights`: field → match weight (log2 Bayes factor) at the field's strongest level | Training ends |
| `comparing` | `part`, `of` | Each comparison run starts: a part, or two parts against each other (`of` is 1 when the population fits in one part) |
| `done` | `records`, `pairs`, `auto`, `review`, `seconds`, `problems` (list of plain-language strings) | Last line on success |
| `error` | `code`, `message` | Last line on failure |

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Done; `done` was the last event |
| 1 | Bad input or profile (missing column, unknown field type, unreadable CSV) |
| 2 | Out of memory |
| 3 | Cancelled (SIGTERM) or failed for another reason |

On any non-zero exit the pairs already written are valid, but the run is incomplete. `--temp-dir` is deleted in every case.

## Over HTTP: `kinlink-runner`

`kinlink-runner` puts the same contract behind one HTTP endpoint, for programs that run Kinlink in a container beside them instead of starting a process. It has no login: run it on `127.0.0.1` (the default) or on a private network only the calling program can reach.

```
kinlink-runner --host 127.0.0.1 --port 8000
```

| Endpoint | Does |
|---|---|
| `GET /health` | `{"status": "ok"}` |
| `POST /run` | One run. Request and response are JSON lines (`application/x-ndjson`) |

**Request body:** the first line is the options, every other line is one record.

```json
{"profile": {"fields": [ … ]}, "threshold": 0.8, "auto_match": 0.99, "memory_limit": "800MB", "threads": 2}
{"id": "NG-000123", "first_name": "Akosua", "surname": "Mensah", "date_of_birth": "1978-03-14", "phone": "0244555018"}
{"id": "SF-004411", "first_name": "Akos", "surname": "Mensa", "phone": "+233 24 455 5018", "source": "existing"}
```

- `profile` is required; the other options are optional and mean the same as the CLI flags.
- Each record has an `id`, the profile's columns, and optionally `source` (`new` or `existing`). Missing keys are missing values.
- The runner saves the records to a temporary file, then starts `kinlink link`, so a run that runs out of memory is killed on its own and the runner keeps serving.

**Response:** one JSON line per pair or event, tagged with `type`, in the order Kinlink writes them:

```json
{"type": "event", "event": "started", "contract": 1, "version": "0.0.1"}
{"type": "event", "event": "reading", "records": 2}
{"type": "pair", "a": "NG-000123", "b": "SF-004411", "probability": 0.9993, "band": "auto", "fields": { … }}
{"type": "event", "event": "done", "records": 2, "pairs": 1, "auto": 1, "review": 0, "seconds": 1.2, "problems": []}
```

The last line is always a `done` or `error` event. A run that the system stopped for using too much memory ends with error code 2.

| Status | When |
|---|---|
| 200 | The run started; the outcome is in the last event |
| 400 | The options line or a record line isn't valid JSON, or there is no profile |
| 429 | Another run is in progress. The runner does one run at a time; try again later |

Nothing is kept: the records file, the profile and DuckDB's spill files are deleted when the run ends or the caller disconnects.
