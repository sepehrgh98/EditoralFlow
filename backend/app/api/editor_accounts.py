"""Invite editors, set credentials, and manage editor sessions."""

import asyncio
import logging
import re
import smtplib
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from app.api.deps import get_settings_from_app
from app.api.workspace import ADMIN_COOKIE, EDITOR_COOKIE, require_admin, set_cookie
from app.core.config import Settings
from app.security.workspaces import hash_password, valid_password
from app.services.editor_mail import send_password_link
from app.storage.editor_accounts import SESSION_SECONDS, EditorAccounts

router = APIRouter(prefix="/editor", tags=["editor accounts"])
logger = logging.getLogger(__name__)
_DUMMY_HASH = "00" * 16 + "$" + "00" * 32


class Email(BaseModel):
    email: str = Field(max_length=254)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        value = value.strip().lower()
        if not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9.-]+\.[a-z]{2,63}", value):
            raise ValueError("Enter a valid email address.")
        return value


class Login(Email):
    password: str = Field(min_length=1, max_length=1024)


class SetPassword(BaseModel):
    token: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")
    password: str = Field(min_length=12, max_length=1024)


class Account(BaseModel):
    id: UUID
    email: str
    status: Literal["invited", "active", "disabled"]


def get_accounts(
    request: Request, settings: Annotated[Settings, Depends(get_settings_from_app)]
) -> EditorAccounts:
    if not settings.demo_mode or not settings.database_url:
        raise HTTPException(404, "Editor accounts are unavailable.")
    return EditorAccounts(settings.database_url.get_secret_value())


Accounts = Annotated[EditorAccounts, Depends(get_accounts)]
Config = Annotated[Settings, Depends(get_settings_from_app)]


async def send_link(settings: Settings, email: str, token: str, *, invite: bool) -> None:
    try:
        await asyncio.to_thread(send_password_link, settings, email, token, invite=invite)
    except (OSError, smtplib.SMTPException):
        logger.warning("Editor password-link delivery failed.")
        if invite:
            raise HTTPException(503, "Invitation email could not be sent. Try again.") from None


def require_mail(settings: Settings) -> None:
    if not (settings.editor_smtp_host and settings.editor_email_from and settings.editor_app_url):
        raise HTTPException(503, "Editor email delivery is unavailable.")


@router.get("/accounts")
async def list_editors(accounts: Accounts, settings: Config) -> list[Account]:
    require_admin(settings)
    return [
        Account.model_validate({"id": account, "email": email, "status": status})
        for account, email, status in await accounts.list()
    ]


@router.post("/accounts/invite", status_code=202)
async def invite_editor(body: Email, accounts: Accounts, settings: Config) -> dict[str, bool]:
    require_admin(settings)
    require_mail(settings)
    token = await accounts.link(body.email, invite=True)
    if token is None:
        raise HTTPException(409, "This editor account is already active or disabled.")
    await send_link(settings, body.email, token, invite=True)
    return {"sent": True}


@router.post("/accounts/{account_id}/disable")
async def disable_editor(account_id: UUID, accounts: Accounts, settings: Config) -> dict[str, bool]:
    require_admin(settings)
    if not await accounts.disable(account_id):
        raise HTTPException(404, "Editor account not found.")
    return {"disabled": True}


@router.post("/password/reset", status_code=202)
async def request_reset(body: Email, accounts: Accounts, settings: Config) -> dict[str, bool]:
    require_mail(settings)
    token = await accounts.link(body.email, invite=False)
    if token:
        await send_link(settings, body.email, token, invite=False)
    return {"accepted": True}


@router.post("/password")
async def set_password(body: SetPassword, accounts: Accounts) -> dict[str, bool]:
    encoded = await asyncio.to_thread(hash_password, body.password)
    if not await accounts.set_password(body.token, encoded):
        raise HTTPException(400, "This password link is invalid or expired.")
    return {"changed": True}


@router.post("/login")
async def login(
    body: Login, request: Request, response: Response, accounts: Accounts, settings: Config
) -> dict[str, bool]:
    credentials = await accounts.credentials(body.email)
    encoded = credentials[1] if credentials else _DUMMY_HASH
    valid = await asyncio.to_thread(valid_password, body.password, encoded)
    if credentials is None or not valid:
        await accounts.failed_login(body.email)
        raise HTTPException(401, "Email or password is incorrect.")
    token = await accounts.login(credentials[0], encoded)
    if token is None:
        raise HTTPException(401, "Email or password is incorrect.")
    await request.app.state.workspaces.admin_logout(request.cookies.get(ADMIN_COOKIE))
    response.delete_cookie(ADMIN_COOKIE, secure=settings.demo_secure_cookies, httponly=True)
    set_cookie(response, EDITOR_COOKIE, token, SESSION_SECONDS, settings)
    return {"signed_in": True}


@router.get("/session")
async def session(request: Request, accounts: Accounts) -> Account | None:
    result = await accounts.session(request.cookies.get(EDITOR_COOKIE))
    return Account(id=result[0], email=result[1], status="active") if result else None


@router.delete("/session")
async def logout(
    request: Request, response: Response, accounts: Accounts, settings: Config
) -> dict[str, bool]:
    await accounts.logout(request.cookies.get(EDITOR_COOKIE))
    response.delete_cookie(EDITOR_COOKIE, secure=settings.demo_secure_cookies, httponly=True)
    return {"signed_in": False}
