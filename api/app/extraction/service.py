from fastapi import HTTPException, status
from pydantic import HttpUrl

from app.extraction.metadata import fetch_metadata
from app.extraction.models import Recipe

from app.extraction.utils import is_this_a_recipe


class ExtractionService:

    async def extract(self, source_url: HttpUrl) -> Recipe:

        metadata = fetch_metadata(source_url)

        if not is_this_a_recipe(metadata.title, metadata.description):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail='The url does not appear to provide enough information to extract a recipe'
            )

        return Recipe(
            name=metadata.title,
            description=metadata.description)
