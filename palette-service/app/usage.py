"""Per-endpoint usage statistics.

Every request is recorded against its *route template* (e.g. /projects/{project_id})
rather than the raw URL, so /projects/1 and /projects/2 count as one endpoint.

Counts live in the database and are updated with an atomic
`UPDATE ... SET calls = calls + 1`, so they stay correct when several replicas
of the service run behind a load balancer (in-memory counters would split
across replicas and reset on every restart).
"""
import time
from datetime import datetime, timezone

from fastapi import FastAPI, Request
from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError
from starlette.concurrency import run_in_threadpool

from .models import EndpointStat


def _record(session_factory, method: str, path: str, status_code: int, ms: float) -> None:
    now = datetime.now(timezone.utc)
    is_error = 1 if status_code >= 400 else 0
    stmt = (
        update(EndpointStat)
        .where(EndpointStat.method == method, EndpointStat.path == path)
        .values(
            calls=EndpointStat.calls + 1,
            errors=EndpointStat.errors + is_error,
            total_ms=EndpointStat.total_ms + ms,
            max_ms=case((EndpointStat.max_ms < ms, ms), else_=EndpointStat.max_ms),
            last_called=now,
        )
    )
    with session_factory() as db:
        if db.execute(stmt).rowcount:
            db.commit()
            return
        try:
            db.add(EndpointStat(method=method, path=path, calls=1, errors=is_error,
                                total_ms=ms, max_ms=ms, first_called=now, last_called=now))
            db.commit()
        except IntegrityError:
            db.rollback()
            db.execute(stmt)
            db.commit()


def install_usage_tracking(app: FastAPI, session_factory) -> None:
    @app.middleware("http")
    async def track_usage(request: Request, call_next):
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            if request.method != "OPTIONS":
                elapsed_ms = (time.perf_counter() - start) * 1000
                route = request.scope.get("route")
                path = getattr(route, "path", None) or "<unmatched>"
                try:
                    await run_in_threadpool(
                        _record, session_factory, request.method, path, status_code, elapsed_ms
                    )
                except Exception:
                    pass


def stats_snapshot(db, service_name: str) -> dict:
    rows = db.execute(select(EndpointStat).order_by(EndpointStat.calls.desc())).scalars().all()
    endpoints = [
        {
            "method": r.method,
            "path": r.path,
            "calls": r.calls,
            "errors": r.errors,
            "avg_ms": round(r.total_ms / r.calls, 2) if r.calls else 0.0,
            "max_ms": round(r.max_ms, 2),
            "first_called": r.first_called,
            "last_called": r.last_called,
        }
        for r in rows
    ]
    return {
        "service": service_name,
        "total_calls": sum(e["calls"] for e in endpoints),
        "endpoints": endpoints,
    }
