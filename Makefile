.PHONY: run test screenshots
run:
	PYTHONPATH=src python -m claimsiq.pipeline
test:
	PYTHONPATH=src python -m pytest -q
