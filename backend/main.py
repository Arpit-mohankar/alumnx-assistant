from fastapi import FastAPI

from app.routes import router

app = FastAPI(title="Alumnx assistant", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(router)
