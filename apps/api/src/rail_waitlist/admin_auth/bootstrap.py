"""Initialize administrator credentials from the installer or a local terminal."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import TYPE_CHECKING, BinaryIO, Literal, TextIO

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from .schemas import UsernamePasswordCredentials

MAX_INPUT_BYTES = 4096
ERROR_MESSAGE = "Administrator bootstrap failed. Check input and database readiness.\n"
BootstrapStatus = Literal["created", "already_configured"]
BootstrapResult = Literal["created", "already_configured", "not_configured"]


async def bootstrap_account(
    session: AsyncSession, credentials: UsernamePasswordCredentials
) -> BootstrapStatus:
    from sqlalchemy.exc import IntegrityError

    from .account_application import add_initial_account, count_accounts

    if await count_accounts(session):
        return "already_configured"
    await add_initial_account(session, credentials)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        # A competing installer or web registration may have committed first. Never reset it.
        if await count_accounts(session):
            return "already_configured"
        raise
    return "created"


async def enroll_local_password(
    session: AsyncSession, credentials: UsernamePasswordCredentials
) -> bool:
    from sqlalchemy import update

    from .account_application import hash_password
    from .models import AdminAccount, utcnow
    from .sso_policy import current_policy

    if (await current_policy(session)).settings.auth_mode != "local":
        return False
    # The conditional update makes concurrent first enrollments mutually exclusive.
    account_id = await session.scalar(
        update(AdminAccount)
        .where(AdminAccount.singleton_slot == 1, AdminAccount.password_hash.is_(None))
        .values(
            username=credentials.username,
            password_hash=await hash_password(credentials.password),
            password_changed_at=utcnow(),
        )
        .returning(AdminAccount.id)
    )
    await session.commit()
    return account_id is not None


async def _enroll(credentials: UsernamePasswordCredentials) -> bool:
    from ..database import SessionFactory, engine

    try:
        async with SessionFactory() as session:
            return await enroll_local_password(session, credentials)
    finally:
        await engine.dispose()


def enroll_from_terminal() -> int:
    import getpass
    import warnings

    from ..config import get_settings
    from .schemas import UsernamePasswordCredentials

    if not sys.stdin.isatty() or get_settings().auth_mode != "local":
        sys.stderr.write("Local authentication and an interactive terminal are required.\n")
        return 1
    try:
        username = input("Administrator ID: ")
        with warnings.catch_warnings():
            # Never let getpass fall back to echoing a password on an unsafe terminal.
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = getpass.getpass("New password: ")
            if password != getpass.getpass("Confirm password: "):
                sys.stderr.write("Passwords do not match.\n")
                return 1
        credentials = UsernamePasswordCredentials(username=username, password=password)
        enrolled = asyncio.run(_enroll(credentials))
    except (Exception, KeyboardInterrupt):
        sys.stderr.write(ERROR_MESSAGE)
        return 1
    if not enrolled:
        sys.stderr.write("No passwordless administrator found. No changes made.\n")
        return 1
    sys.stdout.write("Local administrator password initialized.\n")
    return 0


async def _run(credentials: UsernamePasswordCredentials | None) -> BootstrapResult:
    from ..database import SessionFactory, engine
    from .account_application import count_accounts
    from .sso_policy import current_policy

    try:
        async with SessionFactory() as session:
            if (await current_policy(session)).settings.auth_mode == "oidc":
                if credentials is not None:
                    raise ValueError("password bootstrap disabled")
                return "already_configured"
            if credentials is None:
                return "already_configured" if await count_accounts(session) else "not_configured"
            return await bootstrap_account(session, credentials)
    finally:
        await engine.dispose()


def main(
    stdin: BinaryIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    output = stdout if stdout is not None else sys.stdout
    errors = stderr if stderr is not None else sys.stderr
    try:
        from .schemas import UsernamePasswordCredentials

        source = stdin if stdin is not None else sys.stdin.buffer
        payload = source.read(MAX_INPUT_BYTES + 1)
        if len(payload) > MAX_INPUT_BYTES:
            raise ValueError("input exceeds limit")
        data = json.loads(payload.decode("utf-8"))
        if isinstance(data, dict) and set(data) == {"check_only"} and data["check_only"] is True:
            credentials = None
        elif isinstance(data, dict) and set(data) == {"username", "password"}:
            credentials = UsernamePasswordCredentials.model_validate(data)
        else:
            raise ValueError("invalid input fields")
        status = asyncio.run(_run(credentials))
    except Exception:
        # Validation and database exceptions can contain credentials, SQL parameters or DSNs.
        errors.write(ERROR_MESSAGE)
        return 1
    output.write(json.dumps({"status": status}) + "\n")
    return 0


async def reset_sso_settings() -> bool:
    from sqlalchemy import select

    from ..database import SessionFactory, engine
    from .models import AdminAccount
    from .sso_policy import replace_policy

    try:
        async with SessionFactory() as session:
            account = await session.scalar(select(AdminAccount).with_for_update())
            if account is None or account.sso_settings_ciphertext is None:
                return False
            # Recovery must still work if a key or the saved ciphertext is damaged.
            await replace_policy(session, account, None)
            return True
    finally:
        await engine.dispose()


def reset_from_terminal() -> int:
    if not sys.stdin.isatty():
        sys.stderr.write("An interactive server terminal is required.\n")
        return 1
    try:
        if input("Discard web SSO settings and revoke all sessions? Type RESET: ") != "RESET":
            return 1
        changed = asyncio.run(reset_sso_settings())
    except (Exception, KeyboardInterrupt):
        sys.stderr.write(ERROR_MESSAGE)
        return 1
    sys.stdout.write("Environment login policy restored.\n" if changed else "No web settings.\n")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["--reset-sso-settings"]:
        raise SystemExit(reset_from_terminal())
    if sys.argv[1:] == ["--set-local-password"]:
        raise SystemExit(enroll_from_terminal())
    if sys.argv[1:]:
        raise SystemExit("Unknown bootstrap option.")
    raise SystemExit(main())
