from pathlib import Path
from subprocess import run
from zipfile import ZipFile


def test_installed_inputs(tmp_path: Path) -> None:
    """Both direct and source builds must carry the unchanged runtime inputs."""
    atlas = Path(__file__).resolve().parents[2]
    for options in (["--wheel"], []):
        run(
            ["uv", "build", "--offline", *options, "--out-dir", tmp_path],
            cwd=atlas,
            check=True,
        )
        with ZipFile(next(tmp_path.glob("*.whl"))) as wheel:
            for path in (
                "prompts/formalizer/v1-statement.md",
                "prompts/formalizer/v1-proof.md",
                "formalizer/contracts/lean_check.schema.json",
            ):
                assert wheel.read("atlas/" + path) == (atlas / path).read_bytes()
