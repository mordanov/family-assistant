"""Security schemes and shared request headers for the v1 contract.

The schemes are declared with auto_error=False; enforcement lives in app.api.v1.deps so that
every failure uses the standard error envelope. Contract stubs still publish them in OpenAPI.
"""

from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import Header, HTTPException, Query
from fastapi.security import APIKeyCookie, APIKeyHeader, HTTPBearer

ADMIN_SESSION_COOKIE = "miveralta_admin"

device_bearer = HTTPBearer(
    auto_error=False,
    scheme_name="DeviceBearer",
    description="Short-lived access token of an enrolled Android device.",
)
enrollment_poll = HTTPBearer(
    auto_error=False,
    scheme_name="EnrollmentPollToken",
    description="Opaque polling token of one pending enrollment request. Grants nothing else.",
)
admin_session = APIKeyCookie(
    name=ADMIN_SESSION_COOKIE,
    auto_error=False,
    scheme_name="AdminSession",
    description="HttpOnly, Secure, SameSite=Strict admin Web session cookie.",
)
admin_csrf = APIKeyHeader(
    name="X-CSRF-Token",
    auto_error=False,
    scheme_name="AdminCsrf",
    description="Required on every admin mutation; value from AdminMe.csrf_token.",
)

IdempotencyKey = Annotated[
    UUID,
    Header(
        alias="Idempotency-Key",
        description="Client-generated UUID. A replay returns the original result; "
        "reusing it with a different body is 409 idempotency_key_reused.",
    ),
]
Cursor = Annotated[str | None, Query(description="Opaque cursor from next_cursor.")]
Limit = Annotated[int, Query(ge=1, le=100)]


def not_implemented() -> NoReturn:
    raise HTTPException(501, "Not implemented yet")
