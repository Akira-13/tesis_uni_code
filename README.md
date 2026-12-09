# pds — probabilistic data structures for SYN-flood detection

Experiment code for a thesis comparing a Counting Bloom Filter (CBF) and a
Count-Min Sketch (CMS), at equal memory budget, as SYN-flood detectors for
resource-constrained IoT devices. Source cardinality is estimated by linear
counting over each structure's empty cells.

## Layout

| Path | Contents |
|---|---|
| `core/` | C library: universal hashing, CBF (threshold mode), CMS, linear counting |
| `runner/` | `pds_run`, the window-based detector driven by preprocessed events |
| `tests/` | C unit, theory and runner tests (CTest) |
| `tools/` | Python package `pds_tools`: preprocessing, calibration, scenarios, metrics, figures |
| `containers/` | Development image and wrapper script |
| `data/`, `results/` | Inputs and outputs (not tracked) |

## Usage

The CICIoT2023 captures `BenignTraffic.pcap` and `DDoS-SYN_Flood.pcap` go in
`data/raw/`.

```sh
make image      # build the development container
make test-c     # C tests with ASan
make test-py    # Python tests
make day1       # extract events, calibrate thresholds, build scenarios E0/E2
make day3       # run the experiment matrix on the host
make day4e4     # synthetic random-source flood (E4) and rate sweep
make day4       # aggregate metrics, Welch statistics and figures
```

Results are written to `results/`; figures go to `results/analysis/figures/`.
