.PHONY: run test docker-build local

# One command: build the container and run the full 2-year / 50-account simulation on sample data
run: docker-build
	docker run --rm -v "$(CURDIR)/reports:/app/reports" yubi-pms

docker-build:
	docker build -t yubi-pms .

test: docker-build
	docker run --rm yubi-pms python -m pytest

# No-Docker alternative
local:
	pip install --require-hashes --no-deps -r requirements.lock
	PYTHONPATH=src python -m pms
