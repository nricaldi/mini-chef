from pydantic import BaseModel, HttpUrl


class Recipe(BaseModel):
    name: str
    description: str
    url: HttpUrl
    steps: list[RecipeStep]
    ingredients: list[RecipeIngredient]


class RecipeIngredient(BaseModel):
    clean_name: str
    raw_text: str
    quantity: float | None = None
    unit: str | None = None


class RecipeStep(BaseModel):
    title: str | None
    description: str
    order_number: int


class VideoMetadata(BaseModel):
    description: str
    image_url: str
    title: str


class VideoRequest(BaseModel):
    url: HttpUrl
