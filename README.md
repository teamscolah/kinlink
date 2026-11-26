# Kinlink

Find the same person across social protection programmes, even when every programme wrote them down differently.

A household enrolled in a cash transfer, a school-feeding scheme and an NGO nutrition programme shows up three times, spelled three ways: `Akosua Mensah, 14/03/1978, 0244 555 018`, `MENSAH AKOSUA, 1978-03-14, +233 24 455 5018`, `akos mensa, age 46`. Kinlink reads each programme's data where it already lives, works out which records are the same person, explains why, and gives reviewers a page to confirm or reject each match.

> **Status: 0.0.1, the first release.** It works end to end on realistic synthetic data. It has not yet been used on a real registry. See [Limits](#limits) before you rely on it.

## What it does

- **Reads your data where it is:** CSV files (including Excel exports), MySQL and MongoDB. Kinlink only ever reads.
- **Works with your fields.** Each programme describes its own columns in a YAML file. No fixed schema.
- **Understands the names it will meet.** Word order doesn't matter, honorifics are dropped, and Akan (Twi and Fante), northern Ghanaian and English spellings are recognised as the same name: Kweku/Kwaku, Kodwo/Kojo, Muhammad/Mohammed. Ewe rules are a good first contribution.
- **Copes with real-world dates and phones:**
  - placeholder birth dates (1 January) count as "year only", and an estimated age stands in when no date was recorded;
  - two-digit years are read correctly, and phone numbers in any local or international format are matched;
  - phone numbers that Excel turned into `2.33244E+11` are recognised as lost, not matched.
- **Learns from your data.** Matching weights are learned from each dataset (Fellegi–Sunter, estimated with [Splink](https://github.com/moj-analytical-services/splink)), so a new field needs no hand tuning. A common name, or a phone number shared by a household, counts for less.
- **Explains every match** field by field, and sends uncertain pairs to people rather than deciding them.

## Quick start

The [three-programmes example](examples/three-programmes) has three CSV files, one per programme, ready to link.

**With Docker**, nothing else to install:

```bash
cd examples/three-programmes
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" ghcr.io/teamscolah/kinlink:0.0.1 link kinlink.yaml
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" ghcr.io/teamscolah/kinlink:0.0.1 evaluate kinlink.yaml --truth-column true_person_id
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" -p 127.0.0.1:8000:8000 ghcr.io/teamscolah/kinlink:0.0.1 serve kinlink.yaml --host 0.0.0.0
```

**With Python 3.11 or newer:**

```bash
pip install "kinlink @ git+https://github.com/teamscolah/kinlink@v0.0.1"
cd examples/three-programmes
kinlink link kinlink.yaml
kinlink evaluate kinlink.yaml --truth-column true_person_id
kinlink serve kinlink.yaml
```

Then open <http://127.0.0.1:8000>. Reading from MySQL or MongoDB needs their drivers: `pip install "kinlink[mysql,mongodb] @ git+…"`. The Docker image includes both.

To try a bigger set, `kinlink generate --people 10000 --out examples/ghana/records.csv` writes synthetic Ghanaian records from three programmes, and `examples/ghana/kinlink.yaml` links them. People have Akan, Ewe, Ga and northern names, real day-name conventions, shared household phones, and the errors real registries have. A `true_person_id` column records the right answer, so `evaluate` can score the result.

## Results on synthetic data

Synthetic Ghanaian records from three programmes (`--seed 7`), linked with the example project and `memory_limit: 600MB` on a laptop (Apple Silicon, one run per size). Ages are worked out from the day you run, so expect small differences:

| Records | True pairs | Time | Peak memory | Auto-match precision | Auto-match recall | With review: precision | With review: recall | Exact match recall |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,374 | 456 | 1.1 s | 235 MB | 94.8% | 79.2% | 80.3% | 93.0% | 27.6% |
| 13,717 | 4,468 | 2.7 s | 440 MB | 95.2% | 82.2% | 78.9% | 91.5% | 28.3% |
| 137,972 | 45,978 | 12.2 s | 1,095 MB | 96.5% | 78.3% | 88.3% | 83.9% | 27.8% |
| 1,007,926 | 336,482 | 141.3 s | 3,656 MB | 95.1% | 73.6% | 79.8% | 81.4% | 27.7% |

Peak memory is the whole benchmark process, which also generates the records and scores the result; the link alone, run through `kinlink-runner` in a 1.5 GB container, peaked at 1.04 GB for 1,007,926 records. Recall falls with size because more different people share a village, a birth year and a similar name, so pairs without a matching phone, ID or full birth date score lower (see [Limits](#limits)).

"Exact match" is matching on cleaned name and date of birth, for comparison. Most of the remaining mistakes involve two people in the same household: siblings with the same day name and the same caregiver phone, born a year or two apart. Those land in the review queue rather than being matched automatically.

Run `python benchmarks/run.py --people 1000 10000 100000 730000 --memory-limit 600MB` to reproduce these.

## Using Kinlink from another program

Kinlink can also run without a project file, for programs that hand it records and read back pairs. Records go in as CSV, pairs and progress come out as JSON lines, and nothing is kept:

```bash
kinlink link --profile profile.json --input records.csv --output pairs.jsonl --events stderr
```

`kinlink-runner` offers the same run over HTTP for a program that runs Kinlink in a container beside it:

```bash
docker run --rm -p 127.0.0.1:8000:8000 --entrypoint kinlink-runner ghcr.io/teamscolah/kinlink:0.0.1 --host 0.0.0.0
```

It has no login, so keep it on `127.0.0.1` or a private network. Both are described in [docs/cli-contract.md](docs/cli-contract.md), with sample files in [contract/samples](contract/samples).

## The project file

```yaml
project: lean-season-cash
data_dir: .kinlink            # results, decisions and uploads; relative to this file

source:
  type: csv                   # csv | mysql | mongodb
  path: exports/*.csv         # one file or a pattern
  id: beneficiary_id

fields:
  - name: name
    type: person_name
    from: [first_name, other_names, surname]
    languages: [ak, ha, en]
  - name: birth
    type: birth_date
    from: date_of_birth
    formats: ["%d/%m/%Y", "%Y-%m-%d", "%d-%b-%y"]
    age_column: age
  - name: phone
    type: phone
    from: phone
    country_code: "233"
  - name: national_id
    type: identifier
    from: ghana_card
    pattern: "GHA-\\d{9}-\\d"
  - name: village
    type: category
    from: village

decide:
  auto_match: 0.99            # at or above: matched without review
  review: 0.80                # between review and auto_match: sent to the review page

memory_limit: 1GB             # optional: compare in parts that fit; the same pairs as one run
threads: 4                    # optional: worker threads (default: all cores)
```

Values like `${REGISTRY_PASSWORD}` are read from environment variables, so secrets never go in the file.

### Sources

| Type | Options |
|---|---|
| `csv` | `path`: a file or glob pattern (optional when files are uploaded on the review page). Encoding (UTF-8, UTF-8 with BOM, Windows-1252) and separator (`,` `;` tab `\|`) are detected. Rows with the wrong number of values are reported, not dropped silently. |
| `mysql` | `url`: `mysql://user:password@host:3306/database`, plus `table` or `query`. Only the configured columns are read. |
| `mongodb` | `uri`, `database`, `collection`, optional `filter`. Use dotted paths (`name.first`) for nested fields. |

Use a read-only database user. Kinlink never writes to the source.

### Field types

| Type | Options | Compares |
|---|---|---|
| `person_name` | `languages` (`ak`, `ha`, `en`) | same name · sounds the same · one name contains the other · very similar · similar |
| `birth_date` | `formats`, `placeholders` (`auto`/`none`), `age_column` | same date · same year · within 1, 2 or 10 years · more than 10 years apart |
| `phone` | `country_code` | same number · same last 7 digits |
| `identifier` | `pattern` | same · one character apart |
| `category` | — | same, weighted by how common the value is |

`from` can list several columns, which are joined into one value. Name rules live in `src/kinlink/rules/*.yaml`, and adding a language is a YAML file. A country can add a field type in Python with `kinlink.fields.register_field_type`.

## The review page

- **Queue.** Pairs to review, auto-matched pairs and decided pairs, highest score first.
- **Pair view.** Both records side by side with differences highlighted, how much each field moved the score, and every other record linked to them.
- **Decisions.** *Same person*, *Not the same* or *Unsure*, with a note. A pair marked *Not the same* is never flagged again.
- **Runs.** Start a run and see the history, including any rows that could not be read.
- **CSV upload.** Upload a file, check the detected encoding and separator, preview the first rows and match its columns to the project's. The mapping is remembered for files with the same columns.

## How it works

1. **Standardise** each field by type: name tokens and phonetic keys, parsed dates, international phone numbers.
2. **Block:** generate candidate pairs from the field types (same phone, same ID, or a shared name sound plus the same birth year or village) instead of comparing everyone with everyone. A category where one value covers more than a fifth of the records, such as sex, is never used to make pairs, because its blocks would be too big. A rule that would make more than 100 candidate pairs per record is narrowed (a shared name sound + birth year becomes + village, + the full birth date, or all name sounds alike + birth year), and its narrowing is listed in the run's problems.
3. **Score** each candidate pair with a Fellegi–Sunter model. Weights are learned by expectation maximisation, preferring training pairs that share an ID, then a name, because pairs that only share a phone are often relatives.
4. **Cluster** pairs above the review threshold into groups, and store pairs, explanations and decisions in an embedded DuckDB file.

## Limits

- **No login.** `kinlink serve` binds to `127.0.0.1`. In Docker it needs `--host 0.0.0.0`; publish the port only to `127.0.0.1` or a trusted network.
- **Set a memory limit for large populations.** With `memory_limit` in the project file (or `--memory-limit`), Kinlink learns from a sample of up to 200,000 records and compares the rest in parts that fit, giving the same pairs as one run. 138,000 records ran in 14 seconds using 0.8 GB with a 600 MB limit (1.2 GB without one); 1,000,000 records ran in a 1.5 GB container in about three minutes.
- **Accuracy falls slowly with size.** On the synthetic benchmark, auto-match recall is 82% at 14,000 records, 78% at 138,000 and 74% at 1,000,000, at 95% precision throughout. In a bigger population more different people share a village, a birth year and a similar name, so pairs without a matching phone, ID or full birth date score lower. More evidence (household fields, a district) helps more than looser rules.
- **Full runs only.** Every run rereads the source.
- **People, not households.** Linking two whole households is not built yet.
- **No cross-agency mode yet.** Linking two agencies' data without sharing personal data, using Bloom-filter encodings, is designed but not built.
- **Households confuse the model.** Phone, surname and village are correlated within a household, while the model treats them as independent. Comparing correlated fields jointly is the next accuracy improvement.
- **One process at a time.** The results file is locked while `kinlink serve` runs; start runs from the page.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/ruff check src tests contract benchmarks && .venv/bin/ruff format --check src tests contract benchmarks
.venv/bin/pytest -m "not containers"     # fast suite
.venv/bin/pytest                         # also MySQL and MongoDB tests (needs Docker)
```

See [CONTRIBUTING.md](CONTRIBUTING.md), our [code of conduct](CODE_OF_CONDUCT.md) and [security policy](SECURITY.md).

Kinlink is owned by Scolah Inc and built by [Scolah Engineering](https://teamscolah.github.io). It is released under the [Apache License 2.0](LICENSE); see [NOTICE](NOTICE).
