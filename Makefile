.PHONY: data graph test er impact serve eval
data:
	python3 scripts/generate_data.py --out data --seed 42
graph: data
	PYTHONPATH=src python3 -m cia.build_graph --data data --out build
	PYTHONPATH=src python3 -m cia.validate --build build
test:
	python3 -m pytest -q
er:
	python3 -m pytest -q tests/test_resolve.py::test_report_numbers -s
impact:
	PYTHONPATH=src python3 -m cia.impact $(PART) --build build
serve:
	PYTHONPATH=src python3 -m cia.server
eval: graph
	PYTHONPATH=src python3 -m cia.evaluate --data data --build build --out eval
