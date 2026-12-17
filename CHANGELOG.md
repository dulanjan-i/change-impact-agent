# Changelog

## [0.1.0] - 2026-12-17

### Added
- Synthetic data generator: five messy source systems (PLM, ERP, MES, field service, quality) and a ground-truth answer key
- Core ontology (OWL/Turtle): 11 classes, 10 relations, provenance via reification
- Normalisation rules and one adapter per source system
- Entity resolution with confidence scores and a review queue (accept ≥ 85, margin ≥ 5, review ≥ 70)
- Knowledge graph builder with entity and link provenance
- SHACL shapes and validation report
- Impact query using SPARQL property paths
- MCP server with six read-only tools and guardrails; real agent demo transcript
- Evaluation: entity resolution metrics and 12 rule-picked gold questions
- CI (ruff + tests + evaluation on Python 3.11 and 3.13), Makefile, README, business case

### Fixed
- Part `L-0002` and lot `L-0002` shared an id; tool lookups are now type-aware (found by evaluation)
