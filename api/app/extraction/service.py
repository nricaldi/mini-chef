from fastapi import HTTPException, status
from pydantic import HttpUrl
from google import genai

from app.extraction.generators import generate_recipe_from_metadata
from app.extraction.metadata import fetch_metadata
from app.extraction.models import Recipe
from app.extraction.utils import validate_metadata


class ExtractionService:

    async def extract(self, source_url: HttpUrl) -> Recipe:

        metadata = fetch_metadata(source_url)

        is_recipe, is_complete = validate_metadata(metadata.title, metadata.description)

        if not is_recipe:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail='The url does not appear to provide enough information to extract a recipe'
            )

        client = genai.Client()

        if is_complete:
            recipe = generate_recipe_from_metadata(client, metadata.title, metadata.description)

            return Recipe(
                name=recipe.title,
                description=recipe.description,
                url=recipe.url,
                steps=recipe.steps,
                ingredients=recipe.ingredients
                )
        else:
            # Do video transcription
            # Do video OCR
            # Generate recipe with new details
            # recipe = generate_recipe()
            pass

        # return Recipe(
        #     name=recipe.title,
        #     description=recipe.description,
        #     url=recipe.url,
        #     steps=recipe.steps,
        #     ingredients=recipe.ingredients
        #     )
