import asyncio
import os
from aiohttp import web


async def _health_handler(request: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "service": "NovaSrpBot"})


async def start_health_server(port: int | None = None) -> web.AppRunner:
    resolved_port = int(port or os.getenv("PORT", "10000"))
    app = web.Application()
    app.router.add_get("/", _health_handler)
    app.router.add_get("/health", _health_handler)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", resolved_port)
    await site.start()
    return runner
