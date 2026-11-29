"""paint-service: accounts, personal paint collections, and saved projects."""
import io
import json
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Response, UploadFile, status
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .auth import create_token, current_user, hash_password, require_admin, verify_password
from .db import Base, SessionLocal, engine, get_db, wait_for_db
from .models import EndpointStat, Paint, Project, User
from .schemas import (
    LoginIn,
    PaintIn,
    PaintOut,
    PaletteEntry,
    ProjectOut,
    ProjectUpdate,
    TokenOut,
    UserOut,
)
from .usage import install_usage_tracking, stats_snapshot

SERVICE_NAME = "paint-service"
MAX_IMAGE_BYTES = int(os.getenv("MAX_IMAGE_BYTES", str(10 * 1024 * 1024)))
STORED_IMAGE_MAX_SIDE = 1600
_palette_adapter = TypeAdapter(list[PaletteEntry])


def _seed_admin() -> None:
    """Create (or promote) the admin account named by ADMIN_USERNAME / ADMIN_PASSWORD."""
    username, password = os.getenv("ADMIN_USERNAME", "admin").lower(), os.getenv("ADMIN_PASSWORD")
    if not password:
        return
    with SessionLocal() as db:
        user = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
        if user is None:
            db.add(User(username=username, password_hash=hash_password(password), is_admin=True))
        elif not user.is_admin:
            user.is_admin = True
        try:
            db.commit()
        except IntegrityError:
            db.rollback()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    wait_for_db()
    try:
        Base.metadata.create_all(engine)
    except Exception:
        Base.metadata.create_all(engine)
    _seed_admin()
    yield


app = FastAPI(
    title="Paint Match - paint-service",
    description="Accounts, personal paint collections, and saved painting projects.",
    version="1.0.0",
    lifespan=lifespan,
    root_path=os.getenv("ROOT_PATH", ""),
)
install_usage_tracking(app, SessionLocal)

def _project_out(p: Project) -> ProjectOut:
    return ProjectOut(
        id=p.id, name=p.name, notes=p.notes or "", palette=p.palette or [],
        has_image=p.image is not None,
        image_url=f"/projects/{p.id}/image" if p.image is not None else None,
        created_at=p.created_at, updated_at=p.updated_at,
    )


def _own_project(db: Session, user: User, project_id: int) -> Project:
    project = db.get(Project, project_id)
    if project is None or project.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return project


def _own_paint(db: Session, user: User, paint_id: int) -> Paint:
    paint = db.get(Paint, paint_id)
    if paint is None or paint.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Paint not found")
    return paint


def _normalize_image(data: bytes) -> bytes:
    """Validate the upload, fix phone-camera rotation, shrink it, and re-encode
    as JPEG. Re-encoding also strips EXIF metadata such as GPS location."""
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "Image is larger than 10 MB")
    try:
        img = Image.open(io.BytesIO(data))
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (UnidentifiedImageError, OSError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "File is not a readable image")
    img.thumbnail((STORED_IMAGE_MAX_SIDE, STORED_IMAGE_MAX_SIDE))
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=85)
    return out.getvalue()


def _parse_palette(raw: str | None) -> list[dict]:
    if not raw:
        return []
    try:
        entries = _palette_adapter.validate_python(json.loads(raw))
    except (json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(422, f"Invalid palette: {exc}")
    if len(entries) > 12:
        raise HTTPException(422, "A palette can have at most 12 colors")
    return [e.model_dump() for e in entries]


@app.get("/health", tags=["meta"])
def health():
    return {"status": "ok", "service": SERVICE_NAME}

@app.post("/auth/login", response_model=TokenOut, tags=["auth"])
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    """Sign in with just a username. A new username creates an account (201).
    The admin account is the exception: it also needs its password."""
    user = db.execute(select(User).where(User.username == body.username)).scalar_one_or_none()
    if user is None:
        user = User(username=body.username)
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            user = db.execute(select(User).where(User.username == body.username)).scalar_one()
        else:
            response.status_code = 201
            return TokenOut(access_token=create_token(user), user=UserOut.model_validate(user),
                            new_account=True)
    if user.password_hash:
        if not body.password:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This account needs a password")
        if not verify_password(body.password, user.password_hash):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong password")
    return TokenOut(access_token=create_token(user), user=UserOut.model_validate(user))


@app.get("/auth/me", response_model=UserOut, tags=["auth"])
def me(user: User = Depends(current_user)):
    return user

@app.get("/paints", response_model=list[PaintOut], tags=["paints"])
def list_paints(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.execute(
        select(Paint).where(Paint.user_id == user.id).order_by(Paint.name)
    ).scalars().all()


@app.post("/paints", response_model=PaintOut, status_code=201, tags=["paints"])
def add_paint(body: PaintIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    paint = Paint(user_id=user.id, name=body.name, brand=body.brand, hex=body.hex,
                  name_key=f"{body.name.lower()}|{body.brand.lower()}")
    db.add(paint)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have that paint")
    return paint


@app.put("/paints/{paint_id}", response_model=PaintOut, tags=["paints"])
def update_paint(paint_id: int, body: PaintIn, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    paint = _own_paint(db, user, paint_id)
    paint.name, paint.brand, paint.hex = body.name, body.brand, body.hex
    paint.name_key = f"{body.name.lower()}|{body.brand.lower()}"
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "You already have a paint with that name and brand")
    return paint


@app.delete("/paints/{paint_id}", status_code=204, tags=["paints"])
def delete_paint(paint_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_own_paint(db, user, paint_id))
    db.commit()
    return Response(status_code=204)


@app.get("/projects", response_model=list[ProjectOut], tags=["projects"])
def list_projects(user: User = Depends(current_user), db: Session = Depends(get_db)):
    projects = db.execute(
        select(Project).where(Project.user_id == user.id).order_by(Project.updated_at.desc())
    ).scalars().all()
    return [_project_out(p) for p in projects]


@app.post("/projects", response_model=ProjectOut, status_code=201, tags=["projects"])
async def create_project(
    name: str = Form(..., min_length=1, max_length=200),
    notes: str = Form("", max_length=20000),
    palette: str | None = Form(None, description="JSON array of palette entries"),
    image: UploadFile | None = File(None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    image_bytes = _normalize_image(await image.read()) if image is not None else None
    project = Project(user_id=user.id, name=name.strip(), notes=notes,
                      palette=_parse_palette(palette), image=image_bytes)
    db.add(project)
    db.commit()
    return _project_out(project)


@app.get("/projects/{project_id}", response_model=ProjectOut, tags=["projects"])
def get_project(project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _project_out(_own_project(db, user, project_id))


@app.patch("/projects/{project_id}", response_model=ProjectOut, tags=["projects"])
def update_project(project_id: int, body: ProjectUpdate, user: User = Depends(current_user),
                   db: Session = Depends(get_db)):
    project = _own_project(db, user, project_id)
    if body.name is not None:
        project.name = body.name.strip()
    if body.notes is not None:
        project.notes = body.notes
    if body.palette is not None:
        project.palette = [e.model_dump() for e in body.palette]
    db.commit()
    return _project_out(project)


@app.get("/projects/{project_id}/image", tags=["projects"],
         responses={200: {"content": {"image/jpeg": {}}}})
def project_image(project_id: int, size: str = Query("full", pattern="^(full|thumb)$"),
                  user: User = Depends(current_user), db: Session = Depends(get_db)):
    project = _own_project(db, user, project_id)
    if project.image is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This project has no image")
    data = project.image
    if size == "thumb":
        img = Image.open(io.BytesIO(data))
        img.thumbnail((480, 480))
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=80)
        data = buf.getvalue()
    return Response(content=data, media_type=project.image_mime,
                    headers={"Cache-Control": "private, max-age=3600"})


@app.delete("/projects/{project_id}", status_code=204, tags=["projects"])
def delete_project(project_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    db.delete(_own_project(db, user, project_id))
    db.commit()
    return Response(status_code=204)


@app.get("/admin/stats", tags=["admin"])
def admin_stats(_admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    snapshot = stats_snapshot(db, SERVICE_NAME)
    snapshot["users"] = len(db.execute(select(User.id)).all())
    return snapshot


@app.delete("/admin/stats", status_code=204, tags=["admin"])
def reset_stats(_admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    db.execute(delete(EndpointStat))
    db.commit()
    return Response(status_code=204)
