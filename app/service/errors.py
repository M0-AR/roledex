class ServiceError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


class NotFoundError(ServiceError):
    def __init__(self, code: str, message: str):
        super().__init__(code, message, status=404)
