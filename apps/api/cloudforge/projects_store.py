"""The store dependency, shared by the routes and by sign-in."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from cloudforge.deps import ROOT
from cloudforge.store import Store


@lru_cache
def get_store() -> Store:
    default = ROOT / ".data" / "cloudforge.db"
    return Store(Path(os.environ.get("CLOUDFORGE_DB", default)))


StoreDep = Annotated[Store, Depends(get_store)]
