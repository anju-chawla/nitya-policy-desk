"""Uniform JSON errors: {"error": {"code", "message", "retry_after"}}."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

# fastapi-users error details -> (status, code, message)
_LIBRARY_ERRORS: dict[str, tuple[int, str, str]] = {
    "REGISTER_USER_ALREADY_EXISTS": (
        400,
        "email_taken",
        "An account with this email already exists.",
    ),
    "LOGIN_BAD_CREDENTIALS": (401, "bad_credentials", "Wrong email or password."),
    "LOGIN_USER_NOT_VERIFIED": (401, "not_verified", "Please verify your email first."),
}


class AppError(Exception):
    def __init__(
        self, code: str, message: str, status: int = 400, retry_after: int | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.retry_after = retry_after


def error_body(code: str, message: str, retry_after: int | None = None) -> dict[str, object]:
    return {"error": {"code": code, "message": message, "retry_after": retry_after}}


async def app_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, AppError)
    headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after else None
    return JSONResponse(
        status_code=exc.status,
        content=error_body(exc.code, exc.message, exc.retry_after),
        headers=headers,
    )


async def http_error_handler(_: Request, exc: Exception) -> JSONResponse:
    """Library and framework HTTP errors in our uniform format."""
    assert isinstance(exc, StarletteHTTPException)
    status, code, message = exc.status_code, "http_error", str(exc.detail)
    detail = exc.detail
    if isinstance(detail, dict) and detail.get("code") == "REGISTER_INVALID_PASSWORD":
        status, code, message = 400, "invalid_password", str(detail.get("reason"))
    elif isinstance(detail, str) and detail in _LIBRARY_ERRORS:
        status, code, message = _LIBRARY_ERRORS[detail]
    elif exc.status_code == 401:
        code, message = "unauthorized", "Please log in."
    elif exc.status_code == 403:
        code, message = "forbidden", "You can't do this."
    elif exc.status_code == 404:
        code, message = "not_found", "Not found."
    elif exc.status_code == 405:
        code = "method_not_allowed"
    return JSONResponse(
        status_code=status, content=error_body(code, message), headers=getattr(exc, "headers", None)
    )


async def validation_error_handler(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(p) for p in first.get("loc", []) if p != "body")
    message = f"{where}: {first.get('msg', 'invalid value')}" if where else "Invalid request."
    body = error_body("validation_error", message)
    body["error"]["fields"] = [  # type: ignore[index]
        {"loc": list(e.get("loc", [])), "msg": e.get("msg")} for e in exc.errors()
    ]
    return JSONResponse(status_code=422, content=body)


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)
