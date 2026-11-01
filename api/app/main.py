import logging

from dotenv import load_dotenv
from fastapi import FastAPI

from app.extraction.routes import router


load_dotenv()

logger = logging.getLogger("uvicorn.error")

app = FastAPI()
app.include_router(router)


# TODO - Endpoints

#  /recipes
# - POST

# PURPOSE
# - accept url
# - process recipe
# - return formatted recipe
