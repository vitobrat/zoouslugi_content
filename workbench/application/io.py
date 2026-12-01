"""Finish short blocking transfers or transactions before releasing resources."""

import asyncio


async def offload(function, *args):
    """Do not abandon a thread using a transaction, file or lock on cancellation."""
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            if task.cancelled():
                raise
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    return result
