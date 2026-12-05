from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class Works24Exception(Exception):
    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        code: str = "BAD_REQUEST",
    ):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class InvalidCredentialsError(Works24Exception):
    def __init__(self, message: str = "That email or password doesn't match our records. Please try again."):
        super().__init__(message=message, status_code=status.HTTP_401_UNAUTHORIZED, code="INVALID_CREDENTIALS")


class AccountSuspendedError(Works24Exception):
    def __init__(
        self,
        message: str = "Your account is currently paused or inactive. Please reach out to Works24 Support for help.",
    ):
        super().__init__(message=message, status_code=status.HTTP_403_FORBIDDEN, code="ACCOUNT_SUSPENDED")


class PermissionDeniedError(Works24Exception):
    def __init__(self, message: str = "You don't have access to perform this action in the current workspace."):
        super().__init__(message=message, status_code=status.HTTP_403_FORBIDDEN, code="PERMISSION_DENIED")


class InvalidFileFormatError(Works24Exception):
    def __init__(self, message: str = "Please upload a valid PDF or DOCX file."):
        super().__init__(message=message, status_code=status.HTTP_400_BAD_REQUEST, code="INVALID_FILE_FORMAT")


class ResourceNotFoundError(Works24Exception):
    def __init__(self, message: str = "We couldn't find what you were looking for. It may have been moved or removed."):
        super().__init__(message=message, status_code=status.HTTP_404_NOT_FOUND, code="NOT_FOUND")


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(Works24Exception)
    async def works24_exception_handler(_: Request, exc: Works24Exception) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
        )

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