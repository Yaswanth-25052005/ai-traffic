"""
Domain exceptions for backend service layer.
"""

class ServiceError(Exception):
    """Base exception for all domain service errors."""
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class ValidationError(ServiceError):
    """Raised when request payload or parameters fail validation rules."""
    def __init__(self, message: str):
        super().__init__(message, status_code=400)


class ResourceNotFoundError(ServiceError):
    """Raised when a requested resource does not exist in the database."""
    def __init__(self, message: str = "Resource not found"):
        super().__init__(message, status_code=404)


class DuplicateResourceError(ServiceError):
    """Raised when attempting to insert a resource that violates a unique constraint."""
    def __init__(self, message: str = "Resource already exists"):
        super().__init__(message, status_code=409)


class ResourceConflictError(ServiceError):
    """Raised when an operation conflicts with existing references or foreign keys."""
    def __init__(self, message: str = "Operation conflicts with existing records"):
        super().__init__(message, status_code=409)
