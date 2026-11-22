# Kinlink

Find the same person across social protection programmes, even when every programme wrote them down differently.

A household enrolled in a cash transfer, a school-feeding scheme and an NGO nutrition programme shows up three times, spelled three ways: `Akosua Mensah, 14/03/1978, 0244 555 018`, `MENSAH AKOSUA, 1978-03-14, +233 24 455 5018`, `akos mensa, age 46`. Kinlink reads each programme's data where it already lives, works out which records are the same person, explains why, and gives reviewers a page to confirm or reject each match.

> **Status: prototype.** It works end to end on realistic synthetic data. It has not yet been used on a real registry. See [Limits](#limits) before you rely on it.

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

```bash
pip install -e .
kinlink generate --people 10000 --out examples/ghana/records.csv
kinlink link examples/ghana/kinlink.yaml
kinlink evaluate examples/ghana/kinlink.yaml --truth-column true_person_id
kinlink serve examples/ghana/kinlink.yaml
```

Then open <http://127.0.0.1:8000>.

`generate` writes synthetic Ghanaian records from three programmes. People have Akan, Ewe, Ga and northern names, real day-name conventions, shared household phones, and the errors real registries have. A `true_person_id` column records the right answer, so `evaluate` can score the result.

## Results on synthetic data

10,000 people across three programmes, 13,717 records and 4,468 true duplicate pairs (`--seed 7`). Ages are worked out from the day you run `generate`, so expect small differences:

| Method | Pairs flagged | Precision | Recall |
|---|---:|---:|---:|
| Exact match on cleaned name and date of birth | 1,273 | 99.4% | 28.3% |
| Kinlink, auto-match (≥ 0.99) | 3,850 | 95.2% | 82.1% |
| Kinlink, auto-match + review (≥ 0.80) | 5,166 | 79.1% | 91.5% |

Linking takes about 5 seconds on a laptop. Most of the remaining mistakes involve two people in the same household: siblings with the same day name and the same caregiver phone, born a year or two apart. Those land in the review queue rather than being matched automatically.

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
2. **Block:** generate candidate pairs from the field types (same phone, same ID, or a shared name sound plus the same birth year or village) instead of comparing everyone with everyone.
3. **Score** each candidate pair with a Fellegi–Sunter model. Weights are learned by expectation maximisation, preferring training pairs that share an ID, then a name, because pairs that only share a phone are often relatives.
4. **Cluster** pairs above the review threshold into groups, and store pairs, explanations and decisions in an embedded DuckDB file.

## Limits

- **No login yet.** `kinlink serve` binds to `127.0.0.1`. Do not expose it on a network until authentication lands.
- **Full runs only.** Every run rereads the source.
- **People, not households.** Linking two whole households is not built yet.
- **No cross-agency mode yet.** Linking two agencies' data without sharing personal data, using Bloom-filter encodings, is designed but not built.
- **Households confuse the model.** Phone, surname and village are correlated within a household, while the model treats them as independent. Comparing correlated fields jointly is the next accuracy improvement.
- **One process at a time.** The results file is locked while `kinlink serve` runs; start runs from the page.

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/ruff check src tests && .venv/bin/ruff format --check src tests
.venv/bin/pytest -m "not containers"     # fast suite
.venv/bin/pytest                         # also MySQL and MongoDB tests (needs Docker)
```

See [CONTRIBUTING.md](CONTRIBUTING.md). Kinlink is built by [Scolah Engineering](https://teamscolah.github.io) and released under the [Apache License 2.0](LICENSE).
