FROM debian:trixie-slim@sha256:faa19aad47c2bab02ff384beff2e98af8a452d6a089015a639b502e123d48979 AS toolchain
# Pin the entire dependency tree to the dated archives in the base image.
# Archived metadata expires, but apt still verifies Debian's signatures.
RUN sed -i -e '/^URIs:/d' -e 's|^# http://snapshot.debian.org/|URIs: http://snapshot.debian.org/|' \
        /etc/apt/sources.list.d/debian.sources \
    && apt-get -o Acquire::Check-Valid-Until=false update --error-on=any \
    && apt-get install -y --no-install-recommends ca-certificates curl git zstd \
    && rm -rf /var/lib/apt/lists/*
RUN useradd --create-home --uid 1000 lean
USER lean
WORKDIR /home/lean
ENV PATH="/home/lean/.elan/bin:${PATH}"
RUN set -eu; arch=$(uname -m); \
    case "$arch" in \
      aarch64) sha=dd69d970f615ebe74e2a54cd193f8b7471d1d5facef624808f14f290dec8ee62 ;; \
      x86_64) sha=f81c2e48c1588d4612cd2c8851947898a45ac8d72748a07dff3a5694f1cf589b ;; \
      *) echo "Unsupported architecture: $arch" >&2; exit 1 ;; \
    esac; \
    curl -fsSL "https://github.com/leanprover/elan/releases/download/v4.1.2/elan-$arch-unknown-linux-gnu.tar.gz" -o elan.tar.gz; \
    echo "$sha  elan.tar.gz" | sha256sum -c -; \
    tar xzf elan.tar.gz; ./elan-init -y --default-toolchain none; \
    rm elan.tar.gz elan-init
COPY lean-toolchain ./
RUN elan toolchain install "$(cat lean-toolchain)" && lean --version
COPY lakefile.toml ./

FROM toolchain
COPY lake-manifest.json ./
# Resolve the locked checkouts separately so a cache retry can reuse them.
RUN lake env true
# A dropped connection should only cost the missing archives on the next try.
RUN --mount=type=cache,target=/home/lean/.cache/mathlib,uid=1000,gid=1000 \
    lake exe cache get || lake exe cache get
# The downloader can succeed with missing archives. Check every import offline.
RUN --network=none echo 'import Mathlib' | lake env lean --stdin
COPY Hello.lean ./
CMD ["lake", "env", "lean", "Hello.lean"]
