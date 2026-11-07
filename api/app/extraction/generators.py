from app.extraction.models import Recipe, RecipeStep, RecipeIngredient

from google import genai


def generate_recipe_from_metadata(client: genai.Client, raw_title: str, raw_description: str):
    # TODO
    # use metadata to return a structured recipe

    return Recipe(
        title=title,
        description=description,
        steps=steps,
        ingredients=ingredients
    )
