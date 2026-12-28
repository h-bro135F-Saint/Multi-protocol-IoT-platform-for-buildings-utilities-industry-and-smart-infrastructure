import asyncio
import json
import logging
from contextlib import asynccontextmanager

import psycopg
from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from psycopg_pool import PoolTimeout

from app import (
    accounts,
    auth,
    collection,
    collectors,
    commands,
    demo,
    devices,
    early,
    external,
    jobs,
    maintenance,
    notifications,
    operations,
    programmes,
    report_mail,
    reports,
    telemetry,
)
from app.auth import signed_in
from app.config import settings
from app.db import ALIVE, make_pool

log = logging.getLogger("api")


def notify(tenant_id: str, kind: str) -> None:
    for owner, waiting in list(app.state.streams.values()):
        if owner == tenant_id:
            waiting.add(kind)


async def listen(app: FastAPI) -> None:
    """Relays database notifications to the open dashboards of the same tenant."""
    while True:
        try:
            async with await psycopg.AsyncConnection.connect(settings().database_url, autocommit=True, **ALIVE) as conn:
                await conn.execute("LISTEN tenant_events")
                async for note in conn.notifies():
                    event = json.loads(note.payload)
                    notify(event["tenant_id"], event["kind"])
        except psycopg.OperationalError:
            log.warning("live updates paused, database unavailable")
            await asyncio.sleep(2)


async def play(app: FastAPI) -> None:
    """The public demo: the simulated devices report while a dashboard is open. See demo.py."""
    while True:
        if app.state.streams:
            await asyncio.to_thread(app.state.player.turn)
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.pool = make_pool(settings().database_url)
    app.state.pool.open()
    app.state.streams = {}
    app.state.player = demo.Player(app.state.pool)
    tasks = [asyncio.create_task(listen(app))]
    if settings().demo_live:
        tasks.append(asyncio.create_task(play(app)))
    yield
    for task in tasks:
        task.cancel()
    app.state.pool.close()


app = FastAPI(title="IoT platform", version="0.1.0", lifespan=lifespan)
api = APIRouter(prefix="/api/v1")


@app.middleware("http")
async def keep_demo_open(request: Request, call_next):
    if settings().demo_live and demo.kept(request):
        return JSONResponse({"detail": "Your role does not allow this"}, 403)
    return await call_next(request)


for router in (accounts.mine, accounts.people):
    api.include_router(router)
for module in (auth, devices, commands, collectors, external, telemetry, operations, jobs, notifications, reports, report_mail, programmes,
               collection, maintenance, early, demo):
    api.include_router(module.router)


@api.get("/stream", tags=["telemetry"])
async def stream(request: Request):
    """Server-sent events saying what changed, at most one per second. Data is fetched through the normal API."""
    def check():
        with app.state.pool.connection() as conn:
            return signed_in(request, conn)
    session = await asyncio.to_thread(check)

    async def events():
        # Kept under its own key: two dashboards of one customer look equal, so removing by value could close the wrong one.
        key, entry = object(), (session.tenant_id, set())
        app.state.streams[key] = entry
        try:
            yield "retry: 3000\n\n"
            idle = checked = 0
            while not settings().stream_seconds or checked < settings().stream_seconds:
                checked += 1
                if checked % 30 == 0:  # someone may have signed out or lost access since
                    try:
                        await asyncio.to_thread(check)
                    except HTTPException:
                        return
                    except (psycopg.OperationalError, PoolTimeout):
                        pass
                if entry[1]:
                    kinds = sorted(entry[1])
                    entry[1].clear()
                    idle = 0
                    yield f"data: {json.dumps(kinds)}\n\n"
                elif idle >= 15:
                    idle = 0
                    yield ": still here\n\n"
                idle += 1
                await asyncio.sleep(1)
        finally:
            del app.state.streams[key]

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"})


app.include_router(api)


@app.get("/health", tags=["health"])
def health(request: Request):
    try:
        with request.app.state.pool.connection(timeout=2) as conn:
            beat = conn.execute("SELECT beat_at, broker_connected FROM worker_heartbeat WHERE name = 'ingest'").fetchone()
        return {"status": "ok", "database": "ok", "ingest_worker": beat}
    except (psycopg.OperationalError, PoolTimeout):
        return JSONResponse({"status": "unavailable", "database": "unreachable"}, 503)


@app.get("/status", tags=["health"])
def status(request: Request):
    """For a monitor outside. 200 while readings are taken in and nothing is wrong, otherwise 503. Says no more than that."""
    try:
        with request.app.state.pool.connection(timeout=2) as conn:
            well = conn.execute("""SELECT EXISTS (SELECT 1 FROM worker_heartbeat WHERE name = 'ingest' AND beat_at > now() - interval '2 minutes')
                                     AND NOT EXISTS (SELECT 1 FROM system_problems WHERE since < now() - interval '3 minutes') AS ok""").fetchone()["ok"]
    except (psycopg.OperationalError, PoolTimeout):
        well = False
    return JSONResponse({"status": "ok" if well else "problem"}, 200 if well else 503)
