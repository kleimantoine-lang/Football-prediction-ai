"""Daily synchronization entry point (Open-Matchday -> local PostgreSQL)."""
from __future__ import annotations

from scripts.open_matchday_sync import main


if __name__ == "__main__":
    raise SystemExit(main())
