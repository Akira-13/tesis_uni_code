.POSIX:

RUN = containers/run.sh
PRESET = debug-asan
SYNTH = PYTHONPATH=tools/src /opt/venv/bin/python -m pds_tools.synth

.PHONY: image test-c valgrind purity test-py synth clean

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

clean:
	rm -rf build
