# Examples

All records here are synthetic: generated people, never real ones.

## three-programmes

Three CSV files, one per programme, describing 1,000 people as 1,374 records: a cash transfer (`data/cash-transfer.csv`), school feeding (`data/school-feeding.csv`) and an NGO nutrition programme (`data/ngo-nutrition.csv`). The same person can appear in several files, spelled differently, with different phone formats and missing dates. `kinlink.yaml` reads all three with `path: data/*.csv`.

Each file has a `true_person_id` column with the right answer, so `evaluate` can score the result. Real data won't have one; leave it out of your own files.

With Docker, from this folder:

```bash
cd three-programmes
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" ghcr.io/teamscolah/kinlink:0.0.2 link kinlink.yaml
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" ghcr.io/teamscolah/kinlink:0.0.2 evaluate kinlink.yaml --truth-column true_person_id
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD:/work" -p 127.0.0.1:8000:8000 ghcr.io/teamscolah/kinlink:0.0.2 serve kinlink.yaml --host 0.0.0.0
```

Then open <http://127.0.0.1:8000> to review the pairs. Results go to `.kinlink/` inside the folder; delete it to start again.

With Python, after `pip install`, run the same commands without `docker run … ghcr.io/teamscolah/kinlink:0.0.2`.

Expected result: about 380 pairs matched automatically and 150 sent to review, at 95% precision and 79% recall for the automatic matches.

## ghana

The same project for a larger set you generate yourself:

```bash
kinlink generate --people 10000 --out examples/ghana/records.csv
kinlink link examples/ghana/kinlink.yaml
```

## Your own data

Copy `three-programmes/kinlink.yaml`, point `source.path` at your files, and change each field's `from` to your column names. The [project file reference](../README.md#the-project-file) lists every option.
