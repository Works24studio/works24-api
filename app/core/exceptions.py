import logging
from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class Works24Exception(Exception):
    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        code: str = "BAD_REQUEST",
        extra: dict | None = None,
    ):
        self.message = message
        self.status_code = status_code
        self.code = code
        self.extra = extra or {}
        super().__init__(message)


class InvalidCredentialsError(Works24Exception):
    def __init__(
        self,
        message: str = "That email or password doesn't match our records. Please try again.",
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="INVALID_CREDENTIALS",
        )


class AccountSuspendedError(Works24Exception):
    def __init__(
        self,
        message: str = "Your account has been suspended. Please contact Customer Support for assistance.",
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            code="ACCOUNT_SUSPENDED",
        )


class EmployerRegistrationRequiredError(Works24Exception):
    def __init__(
        self,
        message: str = "You are not registered as an Employer. Please complete Employer Registration to access this section.",
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            code="EMPLOYER_REGISTRATION_REQUIRED",
            extra={
                "action": "COMPLETE_EMPLOYER_REGISTRATION",
                "onboarding_url": "/register/employer",
            },
        )


class RoleSwitchRestrictedError(Works24Exception):
    def __init__(
        self,
        message: str = "Recruiter accounts registered with a company email cannot switch to Employee mode.",
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            code="ROLE_SWITCH_RESTRICTED",
        )


class PermissionDeniedError(Works24Exception):
    def __init__(
        self,
        message: str = "You don't have access to perform this action in the current workspace.",
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            code="PERMISSION_DENIED",
        )


class InvalidFileFormatError(Works24Exception):
    def __init__(self, message: str = "Please upload a valid PDF or DOCX file."):
        super().__init__(
            message=message,
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_FILE_FORMAT",
        )


class ResourceNotFoundError(Works24Exception):
    def __init__(
        self,
        message: str = "We couldn't find what you were looking for. It may have been moved or removed.",
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
            code="NOT_FOUND",
        )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(Works24Exception)
    async def works24_exception_handler(_: Request, exc: Works24Exception) -> JSONResponse:
        payload = {"detail": exc.message, "code": exc.code, **exc.extra}
        return JSONResponse(status_code=exc.status_code, content=payload)

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        first_msg = "Please check your input and try again."
        if errors:
            field = " -> ".join(str(loc) for loc in errors[0].get("loc", []) if loc != "body")
            raw_msg = errors[0].get("msg", "").replace("Value error, ", "")
            first_msg = f"{field.replace('_', ' ').title()}: {raw_msg}" if field else raw_msg
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            content={
                "detail": first_msg,
                "code": "VALIDATION_ERROR",
                "errors": errors,
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        request_id = request.headers.get("X-Request-ID", "unknown")
        logger.exception("Unhandled server exception [request_id=%s path=%s]: %s", request_id, request.url.path, exc)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": "Something went wrong on our end. Please try again in a moment.",
                "code": "INTERNAL_SERVER_ERROR",
                "request_id": request_id,
            },
        )