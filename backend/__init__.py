"""
Backend package initialization.
"""

def __getattr__(name: str):
    if name == "api_bp":
        from backend.routes import api_bp
        return api_bp
    raise AttributeError(f"module 'backend' has no attribute '{name}'")

__all__ = ["api_bp"]

