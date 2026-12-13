import uvicorn
from fastapi import FastAPI

from .config import settings
from .routes import orders, users

app = FastAPI(debug=settings.debug)
app.include_router(users.router)
app.include_router(orders.router)


@app.get("/health")
def health():
    return {"ok": True}


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
