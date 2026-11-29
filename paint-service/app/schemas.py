import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

HEX_PATTERN = r"^#[0-9a-fA-F]{6}$"
USERNAME_RE = re.compile(r"[a-z0-9_.-]{3,30}")



def _normalize_username(v: str) -> str:
    return v.strip().lower()


class LoginIn(BaseModel):
    username: str = Field(examples=["maddie_paints"],
                          description="3-30 characters: letters, numbers, . _ or -")
    password: str | None = Field(default=None, max_length=128,
                                 description="Only needed for the admin account")

    @field_validator("username")
    @classmethod
    def check_username(cls, v: str) -> str:
        v = _normalize_username(v)
        if not USERNAME_RE.fullmatch(v):
            raise ValueError("Username must be 3-30 characters: letters, numbers, . _ or -")
        return v


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    is_admin: bool


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
    new_account: bool = False


class PaintIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    brand: str = Field(default="", max_length=120)
    hex: str = Field(pattern=HEX_PATTERN, examples=["#536878"])

    @field_validator("name", "brand")
    @classmethod
    def strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("hex")
    @classmethod
    def lower_hex(cls, v: str) -> str:
        return v.lower()


class PaintOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    brand: str
    hex: str
    created_at: datetime


class PaletteOption(BaseModel):
    paint_id: int | None = None
    name: str
    brand: str = ""
    hex: str = Field(pattern=HEX_PATTERN)
    delta_e: float | None = None


class PaletteEntry(BaseModel):
    """One color pulled from the photo, plus the paint the user chose for it."""
    hex: str = Field(pattern=HEX_PATTERN)
    share: float | None = Field(default=None, ge=0, le=1)
    chosen: PaletteOption | None = None
    no_close_match: bool = False


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = Field(default=None, max_length=20000)
    palette: list[PaletteEntry] | None = Field(default=None, max_length=12)


class ProjectOut(BaseModel):
    id: int
    name: str
    notes: str
    palette: list[PaletteEntry]
    has_image: bool
    image_url: str | None
    created_at: datetime
    updated_at: datetime
