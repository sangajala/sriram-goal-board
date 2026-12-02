"""Register, sign in, and identify the current user."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from ..db import IntegrityError, Row, connect, utcnow
from ..deps import CurrentUser
from ..schemas import AuthResponse, LoginRequest, RegisterRequest, UserOut
from ..security import create_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest) -> AuthResponse:
    email = body.email.lower().strip()
    with connect() as conn:
        try:
            cursor = conn.execute(
                "INSERT INTO users (email, name, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (email, body.name.strip(), hash_password(body.password), utcnow()),
            )
        except IntegrityError:
            raise HTTPException(status.HTTP_409_CONFLICT, "That email is already registered")
        user_id = int(cursor.lastrowid)
    return AuthResponse(
        token=create_token(user_id),
        user=UserOut(id=user_id, email=email, name=body.name.strip()),
    )


@router.post("/login", response_model=AuthResponse)
def login(body: LoginRequest) -> AuthResponse:
    email = body.email.lower().strip()
    with connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if row is None or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or password is incorrect")
    return AuthResponse(
        token=create_token(int(row["id"])),
        user=UserOut(id=int(row["id"]), email=row["email"], name=row["name"]),
    )


@router.get("/me", response_model=UserOut)
def me(user: Row = CurrentUser) -> UserOut:
    return UserOut(id=int(user["id"]), email=user["email"], name=user["name"])
