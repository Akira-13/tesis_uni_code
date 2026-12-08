.POSIX:

RUN = containers/run.sh
PRESET = debug-asan
SYNTH = PYTHONPATH=tools/src /opt/venv/bin/python -m pds_tools.synth

.PHONY: image test-c valgrind purity test-py synth clean test-py-host day1 day1-events day1-calibrate day1-scenarios day1-slice runner day3 day3-run day3-validate day3-summary day4e4 day4e4-events day4e4-scenarios day4e4-run day4e4-validate day4e4-summary day4 day4-aggregate day4-stats day4-figures day4-prune test-py-analysis

image:
	if command -v podman >/dev/null 2>&1; then \
		podman build -t pds-dev:latest -f containers/dev.Containerfile .; \
	else \
		docker build -t pds-dev:latest -f containers/dev.Containerfile .; \
	fi

test-c:
	$(RUN) sh -c 'cmake --preset $(PRESET) && cmake --build --preset $(PRESET) && ctest --preset $(PRESET) --output-on-failure'

valgrind:
	# Valgrind conflicts with ASan instrumentation, so this uses the
	# sanitizer-free "release" preset instead of $(PRESET).
	$(RUN) sh -c 'cmake --preset release && cmake --build --preset release && cd build/release && ctest --output-on-failure -T memcheck'

purity:
	$(RUN) sh -c 'cmake --preset $(PRESET) && cmake --build --preset $(PRESET) && ctest --preset $(PRESET) --output-on-failure -R purity'

test-py:
	$(RUN) sh -c 'PYTHONPATH=tools/src /opt/venv/bin/pytest tools/tests -q'

# Deterministic synthetic captures (fixed seeds): one benign capture and two
# SYN floods, spoofed (fresh source per packet) and unspoofed (10 bots).
synth:
	mkdir -p data/synth
	PDS_DATA_MODE=rw $(RUN) sh -c '\
		$(SYNTH) benign --seed 1 --out data/synth/benign.pcap && \
		$(SYNTH) attack --seed 2 --out data/synth/attack_spoof.pcap && \
		$(SYNTH) attack --seed 3 --src-pool 10 --out data/synth/attack_nospoof.pcap'

# ---------------------------------------------------------------------------
# Day 1: trace preprocessing, calibration and scenario building (host python).
#
# The raw pcaps are ~2 GB each, so every step that touches a full pcap or a
# full event file runs under a hard memory cap (no swap) and streams its
# input. Override CAP= to change it (e.g. CAP= to disable, not recommended).
# ---------------------------------------------------------------------------
HOSTPY = env PYTHONPATH=tools/src python3 -m
CAP = systemd-run --user --scope -q -p MemoryMax=3G -p MemorySwapMax=0
RAW = data/raw
INTERIM = data/interim
CALDIR = data/calibration
SCENDIR = data/scenarios
TS = 1 0.5 2

test-py-host:
	cd tools && PYTHONPATH=src python3 -m pytest -q --ignore=tests/test_synth.py

day1: day1-events day1-calibrate day1-scenarios

day1-events: $(INTERIM)/benign_events.bin $(INTERIM)/ddos_events.bin

$(INTERIM)/benign_events.bin: $(RAW)/BenignTraffic.pcap
	$(CAP) $(HOSTPY) pds_tools.events --pcap $(RAW)/BenignTraffic.pcap --out $@

$(INTERIM)/ddos_events.bin: $(RAW)/DDoS-SYN_Flood.pcap
	$(CAP) $(HOSTPY) pds_tools.events --pcap $(RAW)/DDoS-SYN_Flood.pcap --out $@

day1-calibrate: $(INTERIM)/benign_events.bin
	$(CAP) $(HOSTPY) pds_tools.calibrate --benign $(INTERIM)/benign_events.bin --T $(TS) --out $(CALDIR)

# E0 = background only; E2 = background + DDoS-SYN_Flood keeping only SYNs to
# the most-targeted host (the flood targets four hosts; the victim is the one
# receiving the most SYNs). E1/E3/E4: add another trace via --attack.
day1-scenarios: day1-calibrate $(INTERIM)/ddos_events.bin
	for t in $(TS); do \
		$(CAP) $(HOSTPY) pds_tools.scenario --name E0 --T $$t \
			--benign $(INTERIM)/benign_events.bin --out $(SCENDIR) || exit 1; \
		$(CAP) $(HOSTPY) pds_tools.scenario --name E2 --T $$t \
			--benign $(INTERIM)/benign_events.bin \
			--attack $(INTERIM)/ddos_events.bin --out $(SCENDIR) || exit 1; \
	done

# Quick end-to-end check on 200k-packet slices (seconds, tiny memory).
day1-slice:
	mkdir -p $(INTERIM)/slice
	$(CAP) tcpdump -nn -r $(RAW)/DDoS-SYN_Flood.pcap -c 200000 -w $(INTERIM)/slice/ddos.pcap
	$(CAP) tcpdump -nn -r $(RAW)/BenignTraffic.pcap -c 1500000 -w $(INTERIM)/slice/benign.pcap
	$(CAP) $(HOSTPY) pds_tools.events --pcap $(INTERIM)/slice/ddos.pcap --out $(INTERIM)/slice/ddos_events.bin
	$(CAP) $(HOSTPY) pds_tools.events --pcap $(INTERIM)/slice/benign.pcap --out $(INTERIM)/slice/benign_events.bin
	$(CAP) $(HOSTPY) pds_tools.calibrate --benign $(INTERIM)/slice/benign_events.bin --T 1 --out $(INTERIM)/slice/cal
	$(CAP) $(HOSTPY) pds_tools.scenario --name E2 --T 1 --benign $(INTERIM)/slice/benign_events.bin \
		--attack $(INTERIM)/slice/ddos_events.bin --calibration-dir $(INTERIM)/slice/cal --out $(INTERIM)/slice/scen

# ---------------------------------------------------------------------------
# Day 3: detector runner and experiment matrix.
#
# The host has cmake/ninja/gcc, so pds_run is built natively (preset
# host-runner: Release, no Unity needed) and runs on the host against data/.
# Its unit tests (tests/runner) are built and run in the container by
# `make test-c`. Results land in results/ (gitignored). Every job runs under
# systemd-run (MemoryMax=1G, no swap) with at most 8 jobs in flight; the
# runner streams events.bin with a fixed buffer. Re-running resumes: runs
# whose .csv/.bin/.json already exist are skipped.
# ---------------------------------------------------------------------------
RUNNER = build/host-runner/pds_run
RESULTS = results
JOBS = 8

runner:
	cmake --preset host-runner
	cmake --build --preset host-runner

day3: runner day3-run day3-validate day3-summary

day3-run: runner
	$(HOSTPY) pds_tools.runs --runner $(RUNNER) --results $(RESULTS) --jobs $(JOBS)

day3-validate:
	$(HOSTPY) pds_tools.runs --runner $(RUNNER) --results $(RESULTS) --validate-only

day3-summary:
	$(HOSTPY) pds_tools.summary --results $(RESULTS) --T 1

# ---------------------------------------------------------------------------
# Day 4: E4, a synthetic random-source SYN flood (provisional stand-in for a
# future hping3 --rand-source lab trace). Events are generated directly (no
# pcap) by pds_tools.synth_events and enter the usual scenario/run pipeline.
#   E4          20000 SYN/s for 600 s, T in $(TS)
#   E4r<rate>   rate sweep, 300 s each, T = 1 s only
# NAME:RATE:DURATION:SEED, one fixed seed per scenario (also kept in meta.json).
# E0/E2 runs are untouched (the matrix is resumable and skips finished runs).
# ---------------------------------------------------------------------------
SYNTHDIR = $(INTERIM)/synth
E4_SPECS = E4:20000:600:40 E4r100:100:300:41 E4r300:300:300:42 E4r1000:1000:300:43 \
           E4r3000:3000:300:44 E4r10000:10000:300:45
E4_SWEEP = E4r100 E4r300 E4r1000 E4r3000 E4r10000
E4_SCENS = E4 $(E4_SWEEP)

day4e4: day4e4-events day4e4-scenarios day4e4-run day4e4-validate day4e4-summary

day4e4-events:
	mkdir -p $(SYNTHDIR)
	for spec in $(E4_SPECS); do \
		name=$${spec%%:*}; rest=$${spec#*:}; \
		rate=$${rest%%:*}; rest=$${rest#*:}; dur=$${rest%%:*}; seed=$${rest#*:}; \
		$(CAP) $(HOSTPY) pds_tools.synth_events --rate $$rate --duration $$dur --seed $$seed \
			--out $(SYNTHDIR)/$${name}_events.bin || exit 1; \
	done

day4e4-scenarios: day4e4-events
	for t in $(TS); do \
		$(CAP) $(HOSTPY) pds_tools.scenario --name E4 --T $$t \
			--benign $(INTERIM)/benign_events.bin \
			--attack $(SYNTHDIR)/E4_events.bin --out $(SCENDIR) || exit 1; \
	done
	for name in $(E4_SWEEP); do \
		$(CAP) $(HOSTPY) pds_tools.scenario --name $$name --T 1 \
			--benign $(INTERIM)/benign_events.bin \
			--attack $(SYNTHDIR)/$${name}_events.bin --out $(SCENDIR) || exit 1; \
	done

day4e4-run: runner day4e4-scenarios
	$(HOSTPY) pds_tools.runs --runner $(RUNNER) --results $(RESULTS) --jobs $(JOBS) --scenarios $(E4_SCENS)

day4e4-validate:
	$(HOSTPY) pds_tools.runs --runner $(RUNNER) --results $(RESULTS) --validate-only --scenarios $(E4_SCENS)

day4e4-summary:
	$(CAP) $(HOSTPY) pds_tools.summary --results $(RESULTS) --T 1 --scenarios $(E4_SCENS)

clean:
	rm -rf build

# ---------------------------------------------------------------------------
# Day 4: per-run metrics, statistics over seeds and figures (tools/.venv).
#
#   python3 -m venv tools/.venv && tools/.venv/bin/pip install -r tools/requirements-analysis.txt
#
# Aggregation streams every sources.bin in chunks (<~0.5 GB RSS per worker) under
# the same hard memory cap as the other host steps, with <= 6 workers. Rows
# already in results/analysis/metrics_runs.csv are reused, so `day4` still works
# after `day4-prune` (which deletes sources.bin only for runs with a row whose
# record count matches the file size; window CSVs are kept).
# ---------------------------------------------------------------------------
VENVPY = env PYTHONPATH=tools/src tools/.venv/bin/python -m
ANALYSIS = results/analysis

day4: day4-aggregate day4-stats day4-figures

day4-aggregate:
	$(CAP) $(VENVPY) pds_tools.aggregate --jobs 6 --out $(ANALYSIS)/metrics_runs.csv

day4-stats:
	$(VENVPY) pds_tools.stats --runs $(ANALYSIS)/metrics_runs.csv --outdir $(ANALYSIS)

day4-figures:
	$(VENVPY) pds_tools.figures --summary $(ANALYSIS)/metrics_summary.csv \
		--runs $(ANALYSIS)/metrics_runs.csv --outdir $(ANALYSIS)/figures

day4-prune:
	$(VENVPY) pds_tools.aggregate --prune --out $(ANALYSIS)/metrics_runs.csv

test-py-analysis:
	cd tools && PYTHONPATH=src .venv/bin/python -m pytest -q --ignore=tests/test_synth.py
