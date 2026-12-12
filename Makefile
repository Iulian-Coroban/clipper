.PHONY: dev up test run worker eval fmt

dev:
	cd backend && uvicorn app.main:app --reload

up:
	docker compose up --build

test:
	cd backend && pytest

# Exemple:
#   make run VIDEO=data/raw/episod1.mp4
#   make run VIDEO=data/raw/episod1.mp4 FROM=select TO=refine FORCE=1
#   make run TRANSCRIPT=data/research/episodes/x/transcript.json
run:
	cd backend && python -m app.pipeline.run \
		$(if $(VIDEO),--video $(VIDEO)) \
		$(if $(TRANSCRIPT),--transcript $(TRANSCRIPT)) \
		$(if $(JOB_ID),--job-id $(JOB_ID)) \
		$(if $(FROM),--from-step $(FROM)) \
		$(if $(TO),--to-step $(TO)) \
		$(if $(FORCE),--force)

worker:
	cd backend && python -m app.worker

eval:
	cd eval && python score.py --pred ../data/jobs/$(JOB)/clips.json --gt ../data/jobs/$(JOB)/ground_truth.json

fmt:
	cd backend && ruff format . && ruff check --fix .
