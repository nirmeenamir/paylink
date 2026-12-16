from fastapi import FastAPI

from src.fees.routes import fees_router
from src.identity.routes import identity_router
from src.shared.error_handlers import register_error_handlers

app = FastAPI(title="PayLink")
register_error_handlers(app)

@app.get("/health")
def health():
    return {"status": "ok"}


app.include_router(identity_router)
app.include_router(fees_router)
