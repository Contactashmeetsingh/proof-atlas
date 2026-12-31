# Local Andy and Lean

Run these commands from the repository root with Docker Compose 2.24+,
Make and uv 0.11.7. For a user-only Docker Desktop installation on macOS,
add the CLI to the current shell with `export PATH="$HOME/.docker/bin:$PATH"`.

```sh
make lint
make test
make andy-help
make lean-hello
make up
sh deploy/test-andy.sh
make down
```

Andy serves the built UI at http://localhost:8765. Its API has no login,
so Compose publishes only on loopback. The smoke test checks the writable
runtime directory, port, health response and HTML entry point. It leaves
Andy running. The named volume keeps Andy's data across `make down`.
An optional root `.env` supplies runtime configuration. No keys are needed
for these checks.

Lean runs once and exits. Its first build downloads the locked toolchain
and precompiled Mathlib cache. Subsequent checks use the image without a
network connection. Run `make lean-hello` to see compiler errors directly.
When upgrading Mathlib, match its `lean-toolchain` and regenerate
`lake-manifest.json` with `lake update` in `atlas/lean_project`.

Atlas uses its own locked Python environment. Andy keeps its upstream
project file, with container versions resolved separately using
`uv pip compile --python 3.11 --universal pyproject.toml --no-annotate --no-header -o deploy/andy-requirements.txt`.
