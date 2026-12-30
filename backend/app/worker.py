"""Optional standalone scheduler and queue consumer: python -m app.worker."""
import asyncio
import signal

from app.database import engine
from app.jobs.scheduler import setup_scheduler, shutdown_scheduler
from app.services.edgar import close_edgar_client
from app.services.performance import configure_telemetry_logging


async def main():
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    setup_scheduler()
    try:
        await stop.wait()
    finally:
        shutdown_scheduler()
        await asyncio.sleep(0)  # let APScheduler cancel local tasks; leases recover interrupted work
        await close_edgar_client()
        await engine.dispose()


if __name__ == "__main__":
    configure_telemetry_logging()
    asyncio.run(main())
