# STATE

## Phase 0 (setup): done
- Branch `build`; .venv with pinned requirements; pytest (3 tests) and `main.py --help` pass.
- Created: .gitignore, CLAUDE.md, scripts/devlog.py, log.txt (ignored, session start logged).
- Created: code/main.py (CLI stub), code/agent/{__init__,config,db,tools,metrics,media,llm,planner,verifier,writer}.py,
  code/evaluation/main.py, code/tests/, code/requirements.txt, code/.env.example, code/README.md (headings).
- config.py: models/limits from env; REASONING_MODEL default qwen/qwen3.8-27b; VISION_MODEL must be set in env.
- Note: `python3` is not on this Windows PATH; use `.venv/Scripts/python`.

## Next: Phase 1 data layer
- Schema/count survey of the 8 SQLite files (no row dumps), then read-only db.py with as_of filtering.
