import os

import uvicorn

from civicpulse.api.app import create_fastapi_app

app = create_fastapi_app()

if __name__ == "__main__":
    host = os.environ.get("API_HOST", "127.0.0.1")
    port = int(os.environ.get("API_PORT", "8007"))
    uvicorn.run("api:app", host=host, port=port, reload=False)
