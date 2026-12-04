from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class Works24Exception(Exception):
    def __init__(self, message: str, status_code: int = status.HTTP_400_BAD_REQUEST, code: str = "BAD_REQUEST"):
        self.message = message
        self.status_code = status_code
        self.code = code
        super().__init__(message)


class InvalidCredentialsError(Works24Exception):
    def __init__(self, message: str = "Invalid email or password."):
        super().__init__(message=message, status_code=status.HTTP_401_UNAUTHORIZED, code="INVALID_CREDENTIALS")


class AccountSuspendedError(Works24Exception):
    def __init__(self, message: str = "Your account is suspended or inactive. Contact support."):
        super().__init__(message=message, status_code=status.HTTP_403_FORBIDDEN, code="ACCOUNT_SUSPENDED")


class PermissionDeniedError(Works24Exception):
    def __init__(self, message: str = "You do not have permission to perform this action."):
        super().__init__(message=message, status_code=status.HTTP_403_FORBIDDEN, code="PERMISSION_DENIED")


class InvalidFileFormatError(Works24Exception):
    def __init__(self, message: str = "Only PDF and DOCX files are accepted."):
        super().__init__(message=message, status_code=status.HTTP_400_BAD_REQUEST, code="INVALID_FILE_FORMAT")


class ResourceNotFoundError(Works24Exception):
    def __init__(self, message: str = "Requested resource was not found."):
        super().__init__(message=message, status_code=status.HTTP_404_NOT_FOUND, code="NOT_FOUND")


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(Works24Exception)
    async def works24_exception_handler(_: Request, exc: Works24Exception) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message, "code": exc.code},
        )