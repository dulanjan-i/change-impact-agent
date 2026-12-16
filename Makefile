.PHONY: data test
data:
	python3 scripts/generate_data.py --out data --seed 42
test:
	python3 -m pytest -q
