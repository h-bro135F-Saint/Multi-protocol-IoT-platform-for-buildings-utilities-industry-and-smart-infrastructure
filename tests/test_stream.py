import asyncio
from contextlib import nullcontext
from types import SimpleNamespace

from app import main


def test_closing_one_dashboard_leaves_the_others_live(monkeypatch):
    monkeypatch.setattr(main, "current", lambda request, conn: SimpleNamespace(tenant_id="t1"))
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
