# Coding Rules and Standards

## Language and Runtime

- Python 3.11+ required
- All new code must pass `ruff check` (linter) and `mypy` (type checker)
- Format with `ruff format` before committing

## Code Style

### General

- No bare `except:` — always catch specific exceptions
- No `print()` in production code — use `logging.getLogger(__name__)`
- No hardcoded file paths — use `app/config.py` Settings
- No magic numbers inline — extract to named constants in config or module-level vars
- Max function length: 40 lines (split if longer)

### Typing

- All public functions must have full type annotations
- Use `from __future__ import annotations` at top of all files
- Prefer `list[T]` over `List[T]`, `dict[K,V]` over `Dict[K,V]` (Python 3.10+ syntax)
- Use `TypedDict` for structured dicts that cross module boundaries

### Async

- FastAPI route handlers must be `async def`
- Database calls must use `aiosqlite` (never `sqlite3` in async context)
- CPU-bound pipeline code (OpenCV, YOLO) runs in sync functions — do NOT wrap in `asyncio.run_in_executor` unless specifically needed for concurrency

### Imports

- Absolute imports only (no relative `from . import`)
- Group: stdlib → third-party → internal, separated by blank lines
- No wildcard imports (`from module import *`)

## Project Structure Rules

- **Business logic** lives in `app/business/` — never in `app/api/` route handlers
- **DB queries** live in `app/database.py` or the relevant business module — not inline in routes
- **Configuration** lives in `app/config.py` — no `os.environ.get()` scattered through the codebase
- **Pipeline code** is CPU-bound and synchronous — keep it in `app/pipeline/`

## Testing Rules

- All business logic in `app/business/` must have unit tests in `tests/`
- All API endpoints must have integration tests using `httpx.AsyncClient`
- Pipeline components (`tripwire.py`, `reentry.py`) must have unit tests with synthetic data
- Test file mirrors source: `app/business/kpi.py` → `tests/test_kpi.py`
- Minimum: 1 happy-path test + 1 edge-case test per public function
- Use `pytest.mark.asyncio` for async tests
- Never test implementation details — test observable behavior

## Database Rules

- Schema changes: add to `app/database.py` `init_db()` only — no migration files needed (SQLite, single-day data)
- Always use parameterized queries — no f-string SQL (SQL injection prevention)
- Batch inserts (100+ rows): use `executemany` not individual `execute` calls
- Never commit `data/store.db` — it's a generated artifact in `.gitignore`

## Docker Rules

- `docker compose up` must complete without manual intervention
- No `COPY . .` in Dockerfile — copy only what's needed (`app/`, `scripts/`)
- Use `python:3.11-slim` base (not `-alpine`, OpenCV needs glibc)
- Always `rm -rf /var/lib/apt/lists/*` after apt-get installs

## Git Rules

- Commit messages: `<type>: <what changed>` (e.g., `feat: add tripwire crossing detection`)
- Types: `feat`, `fix`, `refactor`, `test`, `docs`, `chore`
- Never commit: `data/`, `*.db`, `__pycache__/`, `.env`, `*.pt` (YOLO model weights)
- Run `docker compose up` validation before pushing to main

## Prohibited Patterns

```python
# BAD: hardcoded path
model = YOLO("/home/user/models/yolov11n.pt")

# GOOD: from config
from app.config import settings
model = YOLO(settings.yolo_model)

# BAD: raw dict in API response
@app.get("/metrics")
async def metrics():
    return {"footfall": 42}   # no validation

# GOOD: Pydantic model
@app.get("/metrics", response_model=MetricsResponse)
async def metrics():
    return MetricsResponse(footfall=42, ...)

# BAD: f-string SQL
cursor.execute(f"SELECT * FROM events WHERE track_id = '{track_id}'")

# GOOD: parameterized
cursor.execute("SELECT * FROM events WHERE track_id = ?", (track_id,))
```
