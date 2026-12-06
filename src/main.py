from fastapi import FastAPI

from src.shared.error_handlers import register_error_handlers

app = FastAPI(title="PayLink")
register_error_handlers(app)


@app.get("/health")
def health():
    return {"status": "ok"}
