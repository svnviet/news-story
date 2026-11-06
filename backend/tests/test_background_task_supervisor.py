import asyncio

import pytest

from services.background_task_supervisor import run_supervised


def test_crashing_loop_is_restarted():
    calls = []

    async def loop():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        await asyncio.sleep(3600)

    async def scenario():
        task = asyncio.create_task(
            run_supervised("t", loop, restart_delay_seconds=0)
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    assert len(calls) == 2


def test_loop_that_returns_is_restarted():
    calls = []

    async def loop():
        calls.append(1)

    async def scenario():
        task = asyncio.create_task(
            run_supervised("t", loop, restart_delay_seconds=0)
        )
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    assert len(calls) >= 2
