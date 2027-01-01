"""Check the installed package from outside the checkout."""

import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest


def test_atlas_package() -> None:
    """Isolated mode keeps the checkout from masking broken package discovery."""
    subprocess.run(
        [sys.executable, "-I", "-c", "import atlas; assert atlas.__file__"],
        check=True,
    )


@pytest.mark.parametrize("options", [("--wheel",), ()], ids=["direct", "from-sdist"])
def test_wheel_includes_service_packages(
    tmp_path: Path, options: tuple[str, ...]
) -> None:
    """An editable install can expose files that a production wheel omits."""
    source = Path(__file__).resolve().parents[1]
    project = tmp_path / "atlas"
    service = project / "sample_service"
    service.mkdir(parents=True)
    for filename in ("pyproject.toml", "__init__.py"):
        shutil.copy(source / filename, project)
    (service / "__init__.py").touch()
    (service / "app.py").touch()
    for directory in ("tests", "build", "sample_service/tests"):
        unwanted = project / directory
        unwanted.mkdir()
        (unwanted / "__init__.py").touch()
        (unwanted / "unwanted.py").touch()

    subprocess.run(["uv", "build", "--offline", *options], cwd=project, check=True)
    (wheel,) = (project / "dist").glob("*.whl")
    with ZipFile(wheel) as archive:
        assert "atlas/__init__.py" in archive.namelist()
        assert "atlas/sample_service/app.py" in archive.namelist()
        assert not any(
            name.startswith(
                ("atlas/tests/", "atlas/build/", "atlas/sample_service/tests/")
            )
            for name in archive.namelist()
        )
