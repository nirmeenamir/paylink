from fastapi import FastAPI

from src.biller_catalog.routes import catalog_router
from src.biller_integration.routes import callback_router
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
app.include_router(catalog_router)
app.include_router(callback_router)
