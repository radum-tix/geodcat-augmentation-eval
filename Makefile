# Entry points for rebuilding and checking this artifact.
#
#     make help        what each target does
#     make verify      every gate, fastest first
#     make results     regenerate the deterministic result tables
#     make samples     regenerate the before/after JSON-LD samples
#
# Two properties this file is built to have, because they are what makes
# a dependency graph worth writing down rather than a list of commands:
#
#   1. Changing one input re-runs only what depends on it. Editing
#      `src/metadata/coco.py` re-runs E3 and not E1; editing a corpus
#      record re-runs all four; editing this comment re-runs nothing.
#   2. `make verify` twice in a row does no work the second time. If it
#      does, the graph is wrong and the targets below are lying about
#      what they depend on.
#
# Stamp files under .make/ stand in for targets that write several
# files at once (E1 writes six CSVs) or none at all (pytest). GNU Make
# 3.81 — what macOS ships — has no grouped targets, so a stamp is the
# portable way to say "this ran, and these are its inputs".
#
# One caveat with make 3.81 specifically: it compares timestamps at
# one-second granularity. Edit a file in the same second that a stamp
# was written and make sees it as "not newer" and skips the rebuild.
# This was observed while testing the graph, not deduced. It matters
# only for an edit made within a second of a build finishing; if a
# partial rebuild ever looks wrong, `make clean-stamps` settles it.
# GNU Make 4.x compares sub-second and does not have this behaviour.
#
# Nothing here harvests. The four harvesters need internet and write a
# new snapshot of somebody else's catalogue, so they are not part of any
# build: `eval/README.md` documents running them by hand. Nothing here
# installs either; `make env` tells you what to install and leaves your
# virtualenv alone.

# Prefer the project virtualenv when it exists, so `make` and the
# commands in eval/README.md run the same interpreter.
PY ?= $(shell if [ -x .venv/bin/python ]; then echo .venv/bin/python; else echo python3; fi)

STAMP := .make

# Every stamp depends on this file. A stamp records that a gate passed —
# if the gate's *command* changes, that record is stale, and a verify
# that skipped a rewritten gate would be worse than no verify. The cost
# is that editing this file re-runs everything, comments included.
MAKEFILE := $(lastword $(MAKEFILE_LIST))

# --- Inputs -------------------------------------------------------------
# Spelled out per experiment rather than "all the Python", so that
# property 1 above actually holds.

# The augmentation library, per module rather than wholesale, so an edit
# re-runs only the experiments that import it. Transitive closures are
# spelled out because make has no way to discover a Python import.
#   augmenter -> jsonld, vocab, types        coco     -> (leaf)
#   skeleton  -> vocab, types                vocab    -> types
MOD_PKG       := src/metadata/__init__.py src/metadata/types.py
MOD_VOCAB     := src/metadata/vocab.py $(MOD_PKG)
MOD_AUGMENTER := src/metadata/augmenter.py src/metadata/jsonld.py $(MOD_VOCAB)
MOD_SKELETON  := src/metadata/skeleton.py $(MOD_VOCAB)
MOD_COCO      := src/metadata/coco.py $(MOD_PKG)

SHAPES     := $(shell find tests/fixtures/shacl -type f 2>/dev/null)
HELPERS    := tests/shacl_helpers.py
PROVLIB    := eval/provenance.py
SENTINELS  := eval/manifest_sentinels.py
MANIFEST   := eval/corpus/manifest.csv
CORPUS     := $(shell find eval/corpus -type f ! -name '*.md' ! -name '*.schema.json' 2>/dev/null)
COCO_FIX   := tests/fixtures/sample-coco.json
MAIZE_FIX  := tests/fixtures/input-geodcat.jsonld
SRC_ALL    := $(shell find src eval tests -name '*.py' ! -path '*/__pycache__/*' 2>/dev/null)
TEST_FIX   := $(shell find tests/fixtures -type f 2>/dev/null)
RESULT_CSV := $(wildcard eval/results/*.csv)
PROV_JSON  := $(wildcard eval/results/provenance/*.prov.json)
SCHEMAS    := $(wildcard eval/results/schemas/*.json)

E1_DEPS  := eval/run_e1_conformance.py $(PROVLIB) $(MOD_AUGMENTER) $(MOD_SKELETON) \
            $(HELPERS) $(SHAPES) $(CORPUS)

# The deposit metadata is generated from the citation file, the project
# metadata and the manifest, so it goes stale when any of those moves.
# The RO-Crate additionally encodes the provenance records, so it goes
# stale when a runner runs.
DEPOSIT_SRC := eval/make_deposit_metadata.py eval/cff.py CITATION.cff \
               pyproject.toml $(MANIFEST)
CRATE_SRC   := eval/make_ro_crate.py $(DEPOSIT_SRC) $(PROV_JSON) $(SCHEMAS) \
               $(RESULT_CSV)

# The prose and metadata files the test suite reads as data.
# `tests/test_release_metadata.py` and `tests/test_deposit_metadata.py`
# gate what these files may claim: the retired claims, the per-artefact
# licence statements, the no-score rule, the pointer rule, the version
# agreeing in three places. Without them here, editing NOTICE to say the
# corpus is CC-BY and running `make verify` would print "all gates
# passed" without running the gate that forbids it — the stamp would
# still be newer than every prerequisite.
PROSE := README.md NOTICE LICENSE-DATA LICENSE CITATION.cff CHANGELOG.md \
         DECISIONS.md DEPOSIT.md FAIR-ASSESSMENT.md REPRODUCIBILITY.md \
         eval/README.md eval/results/DICTIONARY.md \
         eval/corpus/manifest.dictionary.md \
         .zenodo.json codemeta.json ro-crate-metadata.json
E2_DEPS  := eval/run_e2_zeroloss.py $(PROVLIB) $(MOD_AUGMENTER) \
            $(HELPERS) $(SHAPES) $(CORPUS)
E3_DEPS  := eval/run_e3_coco.py $(PROVLIB) $(MOD_AUGMENTER) $(MOD_COCO) \
            $(COCO_FIX) $(CORPUS)
E4_DEPS  := eval/run_e4_perf.py $(PROVLIB) $(MOD_AUGMENTER) \
            eval/corpus/synthetic/rich_full.jsonld
SAM_DEPS := eval/build_samples.py $(MOD_AUGMENTER) $(MOD_SKELETON) $(MOD_COCO) \
            $(HELPERS) $(SHAPES) $(MAIZE_FIX) $(CORPUS)

# No parallel builds. `check-results` re-runs the experiment runners,
# which rewrite the very files `test`, `check-dictionaries` and
# `check-provenance` read, so `make -j verify` would race on them and
# report a difference that is an artefact of the scheduling. The gates
# are minutes, not hours; serialising them costs little and the
# alternative is a flaky answer to the one question this repository
# exists to answer.
.NOTPARALLEL:

.PHONY: help verify results samples perf dictionaries lock test env \
        check-results check-provenance check-dictionaries check-lock \
        check-deposit deposit deposit-metadata clean-stamps

# --- Help ---------------------------------------------------------------

help:
	@echo 'Rebuild'
	@echo '  make results            E1, E2, E3 — deterministic, safe to re-run'
	@echo '  make samples            eval/samples/ before/after JSON-LD + conformance.csv'
	@echo '  make perf               E4 — timing; rewrites numbers on every run (see below)'
	@echo '  make dictionaries       JSON Schemas for every results CSV, then validate'
	@echo '  make lock               requirements.lock from requirements*.txt'
	@echo
	@echo 'Check'
	@echo '  make verify             everything below, fastest first'
	@echo '  make test               pytest'
	@echo '  make check-lock         does requirements.lock match the installed closure?'
	@echo '  make check-dictionaries does every CSV match its declared schema?'
	@echo '  make check-provenance   are the committed results still the bytes a run produced?'
	@echo '  make check-deposit      does the deposit metadata match the repository?'
	@echo '  make deposit-metadata   regenerate .zenodo.json, codemeta.json, the RO-Crate'
	@echo '  make deposit            build the corpus and results archives (uploads nothing)'
	@echo '  make check-results      re-run the deterministic runners and byte-compare'
	@echo
	@echo 'Other'
	@echo '  make env                what to install, and whether this Python matches'
	@echo '  make clean-stamps       forget what has run; rebuilds nothing'
	@echo
	@echo 'make perf is deliberately not part of make results: E4 panel (b) is'
	@echo 'wall-clock timing, so re-running it changes committed numbers that no'
	@echo 'gate can check. Run it only when you mean to re-measure.'
	@echo
	@echo "Python in use: $(PY)"

# --- Environment --------------------------------------------------------

env:
	@echo "interpreter:  $(PY)"
	@$(PY) -c 'import sys; print("version:      %d.%d.%d" % sys.version_info[:3])'
	@echo "declared:     3.11.* (pyproject.toml); 3.11.7 exactly (.python-version)"
	@$(PY) -c 'import sys; sys.exit(0 if sys.version_info[:2]==(3,11) else 1)' \
	  && echo "match:        yes" \
	  || echo "match:        NO — this is not the Python the committed results were produced on"
	@echo
	@echo 'install the environment the committed results were produced in:'
	@echo '    $(PY) -m pip install -r requirements.lock'

# --- Rebuild ------------------------------------------------------------

$(STAMP):
	@mkdir -p $(STAMP)

$(STAMP)/e1.stamp: $(E1_DEPS) $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.run_e1_conformance
	@touch $@

$(STAMP)/e2.stamp: $(E2_DEPS) $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.run_e2_zeroloss
	@touch $@

$(STAMP)/e3.stamp: $(E3_DEPS) $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.run_e3_coco
	@touch $@

$(STAMP)/samples.stamp: $(SAM_DEPS) $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.build_samples
	@touch $@

results: $(STAMP)/e1.stamp $(STAMP)/e2.stamp $(STAMP)/e3.stamp
	@echo 'results up to date (E1, E2, E3)'

samples: $(STAMP)/samples.stamp
	@echo 'samples up to date'

# No stamp: E4 writes different numbers every time, so "up to date" is
# not a thing it can be. Asking for it always re-measures.
perf: $(E4_DEPS)
	$(PY) -m eval.run_e4_perf
	@echo
	@echo 'E4 panel (b) numbers have just changed. That is expected: they are'
	@echo 'wall-clock timings of this machine. Panel (a) is untouched unless'
	@echo 'locust stats are present; it is measured against a service that is'
	@echo 'not part of this repository. See eval/results/provenance/e4_perf.prov.json.'

$(STAMP)/dict.stamp: eval/make_dictionaries.py $(SENTINELS) $(RESULT_CSV) $(MANIFEST) $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.make_dictionaries
	@touch $@

dictionaries: $(STAMP)/dict.stamp
	@echo 'data dictionaries and schemas up to date'

$(STAMP)/deposit.stamp: $(CRATE_SRC) $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.make_deposit_metadata
	$(PY) -m eval.make_ro_crate
	@touch $@

deposit-metadata: $(STAMP)/deposit.stamp
	@echo '.zenodo.json, codemeta.json and ro-crate-metadata.json up to date'

# Builds the corpus and results archives. Phony and stampless: it writes
# into dist/, which is not version-controlled, and a reader asking for
# the archives wants them built now rather than skipped because a stamp
# says they were built once. It uploads nothing.
deposit: deposit-metadata
	$(PY) -m eval.make_deposit_archives

# Phony on purpose, with no file rule for requirements.lock. If the lock
# were a make target, `make verify` would quietly regenerate it whenever
# a requirements file was newer — and a gate that repairs the thing it is
# checking is not a gate. Regenerating is an explicit `make lock`.
lock:
	$(PY) -m eval.lock_requirements

# --- Check --------------------------------------------------------------

$(STAMP)/test.stamp: $(SRC_ALL) $(TEST_FIX) $(CORPUS) $(PROSE) pytest.ini \
                    $(MAKEFILE) | $(STAMP)
	$(PY) -m pytest -q
	@touch $@

test: $(STAMP)/test.stamp
	@echo 'test suite passed'

$(STAMP)/lock.stamp: requirements.lock eval/lock_requirements.py $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.lock_requirements --check
	@touch $@

check-lock: $(STAMP)/lock.stamp

$(STAMP)/dictcheck.stamp: eval/make_dictionaries.py $(RESULT_CSV) $(MANIFEST) \
                          $(SCHEMAS) eval/corpus/manifest.schema.json \
                          $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.make_dictionaries --check
	@touch $@

check-dictionaries: $(STAMP)/dictcheck.stamp

$(STAMP)/prov.stamp: $(PROVLIB) $(PROV_JSON) $(RESULT_CSV) $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.provenance --verify
	@touch $@

check-provenance: $(STAMP)/prov.stamp

$(STAMP)/depcheck.stamp: $(CRATE_SRC) .zenodo.json codemeta.json \
                         ro-crate-metadata.json $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.make_deposit_metadata --check
	$(PY) -m eval.make_ro_crate --check
	@touch $@

check-deposit: $(STAMP)/depcheck.stamp

# Re-runs the deterministic runners and byte-compares. Restores the
# modification times of files that came back identical, so a check that
# found nothing wrong leaves the working tree exactly as it was — which
# is also what keeps `make verify` idempotent.
$(STAMP)/regen.stamp: eval/check_regeneration.py $(E1_DEPS) $(E2_DEPS) $(E3_DEPS) $(MAKEFILE) | $(STAMP)
	$(PY) -m eval.check_regeneration
	@touch $@

check-results: $(STAMP)/regen.stamp

# Fastest first, so a broken test is reported in seconds rather than
# after the three minutes check-results takes.
verify: check-lock check-dictionaries check-deposit check-provenance test check-results
	@echo
	@echo 'all gates passed'
	@echo '  lock         requirements.lock matches the installed closure'
	@echo '  dictionaries every CSV with a declared schema matches it (12 of the'
	@echo '               24 results CSVs, the 12 raw locust outputs declaring'
	@echo '               none, plus the corpus manifest)'
	@echo '  deposit      .zenodo.json, codemeta.json and the RO-Crate match their sources'
	@echo '  provenance   committed results still hash to what their run recorded'
	@echo '  tests        pytest'
	@echo '  regeneration deterministic runners reproduce the committed tables'
	@echo
	@echo 'Not covered: E4 (timing, and a service this repository does not'
	@echo 'contain) and the four harvesters (they need internet and would'
	@echo 'write a new snapshot of a catalogue that has since moved on).'
	@echo
	@echo 'A gate whose inputs have not changed since it last passed is'
	@echo 'skipped, so a second `make verify` prints this and runs nothing.'
	@echo 'That is the point of the dependency graph, but if you want the'
	@echo 'gates actually executed — a fresh reviewer should — run'
	@echo '`make clean-stamps` first.'

# --- Other --------------------------------------------------------------

clean-stamps:
	rm -rf $(STAMP)
	@echo 'stamps removed; the next make re-runs every gate'
