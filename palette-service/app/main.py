"""palette-service: pull the main colors out of a photo and match them to paints.

Stateless by design (apart from usage stats), so it can be scaled to as many
replicas as the CPU-heavy palette extraction needs.
"""
import io
import os
import time
from contextlib import asynccontextmanager

import httpx
from fastapi import Depends, FastAPI, File, Form, HTTPException, Response, UploadFile, status
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from .auth import current_claims, require_admin
from .color import extract_palette, match_colors, swatch_color
from .db import Base, SessionLocal, engine, get_db, wait_for_db
from .models import EndpointStat
from .usage import install_usage_tracking, stats_snapshot

SERVICE_NAME = "palette-service"
PAINT_SERVICE_URL = os.getenv("PAINT_SERVICE_URL", "http://localhost:8001")
MAX_IMAGE_BYTES = int(os.getenv("MAX_IMAGE_BYTES", str(10 * 1024 * 1024)))
HEX_PATTERN = r"^#[0-9a-fA-F]{6}$"
Image.MAX_IMAGE_PIXELS = 50_000_000

_http: httpx.AsyncClient | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _http
    wait_for_db()
    try:
        Base.metadata.create_all(engine)
    except Exception:
        Base.metadata.create_all(engine)
    _http = httpx.AsyncClient(base_url=PAINT_SERVICE_URL, timeout=10)
    yield
    await _http.aclose()


app = FastAPI(
    title="Paint Match - palette-service",
    description="Extracts dominant colors from photos (k-means in CIELAB) and finds the "
                "closest paints in a collection (CIEDE2000).",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/palette/docs",
    openapi_url="/palette/openapi.json",
    redoc_url=None,
    root_path=os.getenv("ROOT_PATH", ""),
)
install_usage_tracking(app, SessionLocal)


class PaintRef(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1, max_length=120)
    brand: str = ""
    hex: str = Field(pattern=HEX_PATTERN)


class MatchIn(BaseModel):
    colors: list[str] = Field(min_length=1, max_length=12, examples=[["#f4b393", "#2b3a55"]])
    paints: list[PaintRef] | None = Field(
        default=None, description="Paints to match against. Omit to use the signed-in "
                                  "user's collection from paint-service.")
    top_k: int = Field(default=3, ge=1, le=10)
    threshold: float = Field(default=15.0, gt=0, le=100,
                             description="CIEDE2000 distance above which a color has no close match")


def _decode_image(data: bytes) -> Image.Image:
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Image is larger than 10 MB")
    try:
        img = Image.open(io.BytesIO(data))
        img.draft("RGB", (320, 320))
        return ImageOps.exif_transpose(img)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File is not a readable image")


async def _users_paints(claims: dict) -> list[dict]:
    """Service-to-service REST call: fetch the caller's paints from paint-service,
    forwarding their own token so paint-service applies its normal access control."""
    try:
        r = await _http.get("/paints", headers={"Authorization": f"Bearer {claims['_raw']}"})
    except httpx.HTTPError:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not reach paint-service")
    if r.status_code == 401:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in again")
    if r.status_code != 200:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"paint-service returned {r.status_code}")
    return r.json()


def _analyze(img: Image.Image, k: int, paints: list[dict], top_k: int, threshold: float) -> dict:
    t0 = time.perf_counter()
    palette = extract_palette(img, k)
    t1 = time.perf_counter()
    matches = match_colors([c["hex"] for c in palette], paints, top_k, threshold)
    t2 = time.perf_counter()
    for color, match in zip(palette, matches):
        color.update(match)
    return {
        "colors": palette,
        "paint_count": len(paints),
        "threshold": threshold,
        "timing_ms": {"extract": round((t1 - t0) * 1000, 1), "match": round((t2 - t1) * 1000, 1)},
    }


@app.get("/palette/health", tags=["meta"])
def health():
    return {"status": "ok", "service": SERVICE_NAME}


@app.post("/palette/extract", tags=["palette"])
async def extract(image: UploadFile = File(...), k: int = Form(5, ge=2, le=10)):
    """Public: the main colors of a photo, largest share first. No sign-in needed."""
    img = _decode_image(await image.read())
    t0 = time.perf_counter()
    colors = await run_in_threadpool(extract_palette, img, k)
    return {"colors": colors, "timing_ms": {"extract": round((time.perf_counter() - t0) * 1000, 1)}}


@app.post("/palette/swatch", tags=["palette"])
async def swatch(image: UploadFile = File(...)):
    """Public: the single color of a paint swatch photo, e.g. one saved from a paint
    maker's website. Used by "Add a paint" so users don't have to guess a hex code."""
    img = _decode_image(await image.read())
    try:
        return await run_in_threadpool(swatch_color, img)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc))


@app.post("/palette/match", tags=["palette"])
async def match(body: MatchIn, claims: dict = Depends(current_claims)):
    """Signed in: rank paints against a list of colors."""
    paints = ([p.model_dump() for p in body.paints] if body.paints is not None
              else await _users_paints(claims))
    colors = [c.lower() for c in body.colors]
    for c in colors:
        if len(c) != 7 or not c.startswith("#"):
            raise HTTPException(422, f"Not a #rrggbb color: {c}")
    return {"matches": match_colors(colors, paints, body.top_k, body.threshold),
            "paint_count": len(paints)}


@app.post("/palette/analyze", tags=["palette"])
async def analyze(
    image: UploadFile = File(...),
    k: int = Form(5, ge=2, le=10),
    top_k: int = Form(3, ge=1, le=10),
    threshold: float = Form(15.0, gt=0, le=100),
    claims: dict = Depends(current_claims),
):
    """Signed in: photo -> main colors -> closest paints from *your* collection."""
    img = _decode_image(await image.read())
    paints = await _users_paints(claims)
    return await run_in_threadpool(_analyze, img, k, paints, top_k, threshold)


@app.get("/palette/admin/stats", tags=["admin"])
def admin_stats(_admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    return stats_snapshot(db, SERVICE_NAME)


@app.delete("/palette/admin/stats", status_code=204, tags=["admin"])
def reset_stats(_admin: dict = Depends(require_admin), db: Session = Depends(get_db)):
    db.execute(delete(EndpointStat))
    db.commit()
    return Response(status_code=204)
