.PHONY: dev up test run eval fmt

dev:
	cd backend && uvicorn app.main:app --reload

up:
	docker compose up --build

test:
	cd backend && pytest

# Exemplu: make run VIDEO=data/raw/episod1.mp4 FROM=transcribe
run:
	cd backend && python -m app.pipeline.run --video $(VIDEO) --from $(FROM)

eval:
	cd eval && python score.py --pred ../data/jobs/$(JOB)/clips.json --gt ../data/jobs/$(JOB)/ground_truth.json

fmt:
	cd backend && ruff format . && ruff check --fix .
