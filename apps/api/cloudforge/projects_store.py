"""The store dependency, shared by the routes and by sign-in."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from cloudforge.deps import ROOT
from cloudforge.postgres import PostgresStore
from cloudforge.store import Store
from cloudforge.supabase import SupabaseStore


@lru_cache
def get_store() -> Store | SupabaseStore:
    """Supabase or Postgres when configured, otherwise a local SQLite file."""
    if url := os.environ.get("SUPABASE_URL"):
        keys = [os.environ.get(n) for n in ("SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY")]
        if not all(keys):
            raise RuntimeError("SUPABASE_URL is set but SUPABASE_ANON_KEY or "
                               "SUPABASE_SERVICE_ROLE_KEY is missing")  # fmt: skip
        return SupabaseStore(url, str(keys[0]), str(keys[1]))
    if url := os.environ.get("CLOUDFORGE_DATABASE_URL"):
        return PostgresStore(url)
    default = ROOT / ".data" / "cloudforge.db"
    return Store(Path(os.environ.get("CLOUDFORGE_DB", default)))


StoreDep = Annotated[Store | SupabaseStore, Depends(get_store)]
