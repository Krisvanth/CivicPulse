import os
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from aiohttp import web
from dotenv import load_dotenv
from livekit import api
from livekit.protocol.agent_dispatch import RoomAgentDispatch
from livekit.protocol.room import RoomConfiguration

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get("PORT", "8080"))
HOST = os.environ.get("WEB_HOST", "127.0.0.1")
LOCAL_HOSTS = {
    f"127.0.0.1:{PORT}",
    f"localhost:{PORT}",
    f"0.0.0.0:{PORT}",
    "127.0.0.1",
    "localhost",
}


def create_app(url: str, api_key: str, api_secret: str) -> web.Application:
    project = urlsplit(url)
    livekit_configured = (
        project.scheme == "wss"
        and bool(project.hostname)
        and bool(api_key)
        and bool(api_secret)
    )
    allow_any_host = os.environ.get("ALLOW_ANY_HOST", "").strip().lower() in {"1", "true", "yes"}

    @web.middleware
    async def local_only(request: web.Request, handler):
        if not allow_any_host and request.host not in LOCAL_HOSTS:
            raise web.HTTPForbidden(text="This demo only accepts localhost requests.")
        return await handler(request)

    async def start_session(request: web.Request) -> web.Response:
        if not livekit_configured:
            raise web.HTTPServiceUnavailable(
                text="Set LIVEKIT_URL (wss://), LIVEKIT_API_KEY and LIVEKIT_API_SECRET in .env.local."
            )
        origin = request.headers.get("Origin")
        if origin and origin not in {f"http://{request.host}", f"https://{request.host}"}:
            raise web.HTTPForbidden(text="Start the session from the CivicPulse page.")
        session_id = uuid4().hex
        token = (
            api.AccessToken(api_key, api_secret)
            .with_identity(f"caller-{session_id}")
            .with_ttl(timedelta(minutes=5))
            .with_grants(api.VideoGrants(
                room_join=True,
                room=f"civicpulse-{session_id}",
                can_publish_sources=["microphone"],
            ))
            .with_room_config(RoomConfiguration(
                departure_timeout=10,
                agents=[RoomAgentDispatch(agent_name="civicpulse-browser-intake")],
            ))
            .to_jwt()
        )
        return web.json_response({"url": url, "token": token}, headers={"Cache-Control": "no-store"})

    app = web.Application(middlewares=[local_only])
    for route, file_path in {
        "/": ROOT / "web" / "index.html",
        "/app.js": ROOT / "web" / "app.js",
        "/styles.css": ROOT / "web" / "styles.css",
        "/livekit.js": ROOT / "node_modules" / "livekit-client" / "dist" / "livekit-client.umd.js",
    }.items():
        async def asset(_request: web.Request, path=file_path) -> web.FileResponse:
            return web.FileResponse(path)

        app.router.add_get(route, asset)
    app.router.add_post("/session", start_session)
    return app


if __name__ == "__main__":
    load_dotenv(ROOT / ".env.local")
    if not (ROOT / "node_modules" / "livekit-client" / "dist" / "livekit-client.umd.js").is_file():
        raise SystemExit("Install the browser SDK with npm ci before running web.py.")
    app = create_app(
        os.environ.get("LIVEKIT_URL", ""),
        os.environ.get("LIVEKIT_API_KEY", ""),
        os.environ.get("LIVEKIT_API_SECRET", ""),
    )
    web.run_app(app, host=HOST, port=PORT)
