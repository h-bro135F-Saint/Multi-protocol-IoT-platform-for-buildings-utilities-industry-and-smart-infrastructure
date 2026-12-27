import asyncio
from contextlib import nullcontext
from types import SimpleNamespace

from app import main
from fastapi import HTTPException


def test_closing_one_dashboard_leaves_the_others_live(monkeypatch):
    monkeypatch.setattr(main, "signed_in", lambda request, conn: SimpleNamespace(tenant_id="t1"))
    monkeypatch.setattr(main.app, "state", SimpleNamespace(pool=SimpleNamespace(connection=nullcontext), streams={}))

    async def scenario():
        first, second = [(await main.stream(None)).body_iterator for _ in range(2)]
        await anext(first)
        await anext(second)
        await second.aclose()
        main.notify("t1", "telemetry")
        main.notify("t2", "alarm")
        return await asyncio.wait_for(anext(first), 3)

    assert asyncio.run(scenario()) == 'data: ["telemetry"]\n\n'


def test_live_updates_end_when_the_person_loses_access(monkeypatch):
    asked = []

    def signed_in(request, conn):
        asked.append(1)
        if len(asked) > 1:
            raise HTTPException(401, "Session ended")
        return SimpleNamespace(tenant_id="t1")

    async def at_once(_):
        pass
    monkeypatch.setattr(main, "signed_in", signed_in)
    monkeypatch.setattr(main, "asyncio", SimpleNamespace(to_thread=asyncio.to_thread, sleep=at_once))
    monkeypatch.setattr(main.app, "state", SimpleNamespace(pool=SimpleNamespace(connection=nullcontext), streams={}))

    async def scenario():
        async for _ in (await main.stream(None)).body_iterator:
            pass
    asyncio.run(asyncio.wait_for(scenario(), 5))
    assert len(asked) == 2 and not main.app.state.streams
