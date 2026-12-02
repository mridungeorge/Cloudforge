"""Shared dependencies."""

import os
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends

from cloudforge.catalog.loader import Catalog, load_catalog

ROOT = Path(__file__).resolve().parents[3]


@lru_cache
def get_catalog() -> Catalog:
    default = ROOT / "packages" / "catalog"
    return load_catalog(Path(os.environ.get("CLOUDFORGE_CATALOG_DIR", default)))


CatalogDep = Annotated[Catalog, Depends(get_catalog)]
