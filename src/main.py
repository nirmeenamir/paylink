from fastapi import FastAPI

from src.shared.error_handlers import register_error_handlers
from src.identity.routes import identity_router

app = FastAPI(title="PayLink")
register_error_handlers(app)

@app.get("/health")
def health():
    return {"status": "ok"}


app.include_router(identity_router)
