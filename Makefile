.PHONY: data test er
data:
	python3 scripts/generate_data.py --out data --seed 42
test:
	python3 -m pytest -q
er:
	python3 -m pytest -q tests/test_resolve.py::test_report_numbers -s
