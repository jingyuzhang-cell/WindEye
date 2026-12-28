# New Report Module

`backend/new_report` is the offline, batch-oriented regulatory community analysis workspace.

Structure:

- `code/`: online deterministic report engine and maintained reusable analysis logic.
- `docs/`: current operator docs in `docs/report/` and historical notes in `docs/archive/`.
- `tests/`: validation scripts separated from production code.

Generated outputs are written to `D:\\Code\\WindEye\\backend\\report_outputs` through `backend/.env`.
