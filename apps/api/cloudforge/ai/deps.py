"""The AI catalog as a route dependency."""

from typing import Annotated

from fastapi import Depends

from cloudforge.ai.catalog import AiCatalog, load_ai_catalog
from cloudforge.deps import CatalogDep


def get_ai_catalog(catalog: CatalogDep) -> AiCatalog:
    return load_ai_catalog(catalog.root)


AiCatalogDep = Annotated[AiCatalog, Depends(get_ai_catalog)]
