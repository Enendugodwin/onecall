"""Background sweeper: expires overdue provider offers and triggers fallback."""

from __future__ import annotations

import asyncio
import logging

from .context import AppContext
from .services import dispatch

logger = logging.getLogger("onecall.sweeper")


def sweeper_tick(ctx: AppContext, *, now=None) -> list[dict]:
    with ctx.session() as db:
        return dispatch.expire_overdue_offers(
            db,
            now=now,
            timeout_seconds=ctx.settings.offer_timeout_seconds,
            emit=ctx.emit,
            sender=ctx.sender,
            public_base_url=ctx.settings.public_origin,
        )


async def sweeper_loop(ctx: AppContext) -> None:
    interval = max(0.2, float(ctx.settings.sweeper_interval_seconds))
    while True:
        await asyncio.sleep(interval)
        try:
            results = await asyncio.to_thread(sweeper_tick, ctx)
            if results:
                logger.info("Sweeper expired %d offer(s)", len(results))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Sweeper tick failed")
