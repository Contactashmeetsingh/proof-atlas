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
No keys are needed for these checks. The optional root `.env` only supplies
API keys. You still need to select a provider in Andy.

Use the host installation for the [baseline run](../docs/baseline-run.md).
In the container, an upstream font bug prevents PDF export. The Markdown
report works.

`make up` waits for Andy to become healthy. Lean is in a separate Compose
profile so this command avoids the large Lean build. `make lean-hello`
runs Lean once and exits. Its first build downloads the locked toolchain
and precompiled Mathlib cache. Subsequent checks use the image without a
network connection. Run `make lean-hello` to see compiler errors directly.
When upgrading Mathlib, match its `lean-toolchain` and regenerate
`lake-manifest.json` with `lake update` in `atlas/lean_project`.

The Lean image uses the dated Debian archives recorded in the pinned
base image. This keeps older packages available when mirrors move on.
To pick up Debian security fixes, refresh the base digest and check the
snapshot dates in `/etc/apt/sources.list.d/debian.sources` before rebuilding.

Atlas uses its own locked Python environment. Andy keeps its upstream
project file, with container versions resolved separately using
`uv pip compile --python 3.11 --universal pyproject.toml --no-annotate --no-header -o deploy/andy-requirements.txt`.
