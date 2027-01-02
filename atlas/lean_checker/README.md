# Lean checker

The checker asks Lean whether a proof establishes the exact statement supplied
by the caller. A verdict says nothing about how well it translates the English.

Contract version 2 checks caller text against `contracts/lean_check.banned.json`.
A clean axiom report can still hide a forged theorem, so the checker runs
`leanchecker Check` on the request's compiled module before returning `proved`.
Compilation and rechecking share one timeout. A kernel rejection gives
`kernel_recheck`. If the recheck cannot run, the service returns HTTP 500.

From the repository root, run `make test` for the policy and parser tests or
`make test-lean` for the live HTTP suite. To keep the service running, use

```sh
docker compose -f deploy/docker-compose.yml up --build --wait lean
docker compose -f deploy/docker-compose.yml exec lean curl -fsS \
  --unix-socket /home/lean/run/checker.sock http://localhost/check \
  --json '{"mode":"proof","name":"demo","statement":"True","proof_body":"trivial"}'
make down
```

The container has no network interface beyond loopback. Compose clients can
mount the `lean-run` volume read-only and use HTTP over `checker.sock`.
Keep this socket private. The text checks are not a sandbox for hostile code.

Wait for `GET /health` before submitting work. Retry HTTP 503 (warming up or
three checks active) and 500 (checker failure). Only HTTP 200 carries a verdict.
The 6 GiB memory limit includes Mathlib's file cache. A cold import can take
several minutes. Each attempt has a five-minute limit and failures retry
after five seconds. Compose allows two attempts before counting failed probes.
See the [contract](../../contracts/lean_check.md) for the message coordinates
and the version fields to include in cache keys.
