# Benchmark results

Run 2026-11-22 on Darwin arm64, Python 3.13.4, `--seed 7`, the example Ghana project, memory limit 600MB.

| Records | True pairs | Time | Peak memory | Auto-match precision | Auto-match recall | With review: precision | With review: recall | Exact match recall |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1,374 | 456 | 1.1 s | 235 MB | 94.8% | 79.2% | 80.3% | 93.0% | 27.6% |
| 13,717 | 4,468 | 2.7 s | 440 MB | 95.2% | 82.2% | 78.9% | 91.5% | 28.3% |
| 137,972 | 45,978 | 12.2 s | 1,095 MB | 96.5% | 78.3% | 88.3% | 83.9% | 27.8% |
| 1,007,926 | 336,482 | 141.3 s | 3,656 MB | 95.1% | 73.6% | 79.8% | 81.4% | 27.7% |

Peak memory is the whole benchmark process, which also generates the records and scores the result.
