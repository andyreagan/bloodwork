# uv supplies pyyaml so the build does not depend on which python3 is on PATH.
PYTHON ?= uv run --no-project --with pyyaml python3

# Wearable databases the pages are built from; listing them as
# prerequisites makes `make` rebuild when the data changes, not only the code.
STRAVA_DB = $(HOME)/projects/2026/03-strava-database/strava.db
WHOOP_DB  = $(HOME)/projects/2026/03-whoop-database/whoop.db
GARMIN_DB = $(HOME)/projects/2026/03-garmin-database/garmin.db
DBS = $(STRAVA_DB) $(WHOOP_DB) $(GARMIN_DB)

# VO2max, FTP, weight and race history live in health-other; lifts in
# strength-database.  fitness_sources.py reads both.
FITNESS = fitness_sources.py $(HOME)/projects/2026/12-health-other/other_data.yaml \
          $(HOME)/projects/2026/12-strength-database/strength.db

.PHONY: all update clean

all: index.html fitness.html correlations.html models.html bioage.html

update: all
	git add -A
	git commit -m "Regenerate dashboards $(shell date +%Y-%m-%d)" || true
	git push

index.html: generate.py ranges.py bloodwork_data.yaml $(FITNESS) $(STRAVA_DB)
	$(PYTHON) generate.py

fitness.html: generate_fitness.py bloodwork_data.yaml $(FITNESS) $(DBS)
	$(PYTHON) generate_fitness.py

correlations.html: generate_correlations.py bloodwork_data.yaml $(FITNESS) $(DBS)
	$(PYTHON) generate_correlations.py

models.html: generate_models.py bloodwork_data.yaml $(FITNESS) $(DBS)
	$(PYTHON) generate_models.py

bioage.html: generate_bioage.py bioage.py $(FITNESS) bioage/models.json bloodwork_data.yaml shell.py ar.js
	$(PYTHON) generate_bioage.py

clean:
	rm -f index.html fitness.html correlations.html models.html bioage.html bioage.json
