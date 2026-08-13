"""Andy package."""

__version__ = "0.1.0"

__all__ = ["AndyApp"]


def __getattr__(name):
    """Lazily expose compatibility exports."""
    if name == "AndyApp":
        from andy.app import AndyApp

        return AndyApp
    raise AttributeError(name)
