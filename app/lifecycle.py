"""Single service owner per data directory, including across processes."""

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager, contextmanager
from logging.handlers import RotatingFileHandler
from . import engine, news, store as db
from .runtime import OFFLINE


@contextmanager
def service_lock(directory):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / "service.lock").open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise RuntimeError(
                "此数据目录已由其他服务使用或无法锁定，请检查已运行的研序窗口和目录权限。"
            ) from exc
        yield


log = logging.getLogger("research")


def configure_logging():
    """Write request and error logs to data/app.log, rotated at 1 MB."""
    if log.handlers:
        return
    try:
        handler = RotatingFileHandler(
            db.DATA / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False
    except OSError:
        log.addHandler(logging.NullHandler())


@asynccontextmanager
async def services(_app):
    db.initialize()
    db.recover_interrupted()
    configure_logging()

    async def backups():
        while True:
            try:
                await asyncio.to_thread(db.backup)
            except Exception:
                log.exception("automatic backup failed")
            await asyncio.sleep(3600)

    backup_job = asyncio.create_task(backups())
    db.execute(
        "UPDATE news_runs SET status='interrupted',ended=?,error='服务重启，更新已中断' WHERE status='running'",
        (time.time(),),
    )
    # Isolated test servers must never fetch external papers or invoke real models.
    news_job = (
        None
        if OFFLINE or os.environ.get("SCHOLAR_TEST_ROOT")
        else asyncio.create_task(news.scheduler())
    )
    log.info("service started; data=%s", db.DATA)
    try:
        yield
    finally:
        backup_job.cancel()
        if news_job:
            news_job.cancel()
        news_jobs = list(news.JOBS)
        for job in news_jobs:
            job.cancel()
        await asyncio.gather(*([news_job] if news_job else []), *news_jobs, return_exceptions=True)
        await asyncio.gather(backup_job, return_exceptions=True)
        jobs = list(engine.JOBS.values())
        for job in jobs:
            job.cancel()
        if jobs:
            await asyncio.gather(*jobs, return_exceptions=True)
        log.info("service stopped")


@asynccontextmanager
async def lifespan(application):
    with service_lock(db.DATA):
        async with services(application):
            yield
