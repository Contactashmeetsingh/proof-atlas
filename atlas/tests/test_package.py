"""Check the installed package from outside the checkout."""

import subprocess
import sys


def test_atlas_package() -> None:
    """Isolated mode keeps the checkout from masking broken package discovery."""
    subprocess.run(
        [sys.executable, "-I", "-c", "import atlas; assert atlas.__file__"],
        check=True,
    )
