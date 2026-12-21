# Build from the repository root on linux/amd64.
FROM debian:stable-slim@sha256:a64d9dbf633e2a2503afac76be521dc25d9b5765150b30d31a3914d4ae969cab AS tools
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates curl bzip2 xz-utils build-essential cmake patch python3-hatchling
WORKDIR /build

FROM tools AS weather
RUN curl -fsSL --retry 2 -o /usr/local/bin/micromamba \
    https://github.com/mamba-org/micromamba-releases/releases/download/2.3.0-0/micromamba-linux-64 \
    && echo '017637a4b594fe0fb5da6f6bb643ea1acbc91cc8281fc8f2b49ad125578a4814  /usr/local/bin/micromamba' | sha256sum -c - \
    && chmod +x /usr/local/bin/micromamba
COPY examples/clear-creek/noaa/install.sh examples/clear-creek/noaa/linux-64.txt noaa/
# ESMF embeds the absolute prefix. Keep it unchanged in the final image.
RUN ./noaa/install.sh /opt/noaa

# Use NGIAB's Python at runtime. The full conda environment stays in the builder.
RUN --mount=type=bind,source=docker/noaa-runtime.sh,target=/build/noaa-runtime.sh \
    bash /build/noaa-runtime.sh

FROM tools AS pet
COPY examples/clear-creek/pet/ pet/
RUN ./pet/build.sh /build/patched

FROM tools AS example
# Assemble the case and launcher files without shipping archives or installers.
RUN --mount=type=bind,source=examples/clear-creek,target=/src \
    set -e; cd /src; mkdir -p /runtime/example; \
    for model in model252 model400; do \
        case_dir="/runtime/cases/$model"; mkdir -p "$case_dir"; \
        ./data/unpack.sh "$model" "$case_dir/data"; \
        ln -s /results "$case_dir/outputs"; \
    done; \
    cp --parents *.py nextgen.sh visualize.sh discharge.html noaa/runtime.sh data/README.md /runtime/example/

FROM awiciroh/ciroh-ngen-image@sha256:d5ee1a6c15c025f9be2f9ce140dd9cdc2e933bc30f531a41f180d45b15c8ab17 AS ngiab

FROM tools AS packages
COPY --from=ngiab /root/.cargo/bin/uv /usr/local/bin/uv
# Install only the two added runtime wheels, retaining NGIAB's scientific stack.
COPY docker/numba.txt .
RUN uv pip install --target /build/site --python-version 3.11 --only-binary :all: \
    --require-hashes --no-deps -r numba.txt
COPY packages/ packages/
RUN set -e; for project in hlm-ng hlm-models; do \
        uv build --wheel --python /usr/bin/python3 --out-dir /build/wheels "packages/$project"; \
    done; \
    for wheel in wheels/*.whl; do python3 -m zipfile -e "$wheel" /build/site; done

FROM ngiab
LABEL org.opencontainers.image.source="https://github.com/rmolina/hlm-ng"
# Keep the large NOAA environment cached when the packages or example change.
COPY --from=weather /runtime/noaa/ /opt/noaa/
# Replace the target of NGIAB's existing libpetbmi.so symlink.
COPY --from=pet /build/patched/libpetbmi.so /dmod/shared_libs/libpetbmi.so.1.0.0
COPY --from=pet /build/patched/check /build/patched/source/LICENSE \
    /build/pet/test-config.txt /build/pet/restore-height.patch /opt/pet/
COPY --from=packages /build/site/ /ngen/.venv/lib/python3.11/site-packages/
COPY --from=example /runtime/ /
COPY docker/entrypoint.sh /usr/local/bin/hlm-ng
RUN mkdir /results && chown 1000:1000 /results
ENV HLM_NG_SOLVER=numba NUMBA_NUM_THREADS=1
ENV HOME=/tmp PYTHONPATH=/example PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
WORKDIR /cases
USER 1000:1000
RUN --network=none /usr/local/bin/hlm-ng --check
ENTRYPOINT ["/usr/local/bin/hlm-ng"]
CMD ["auto"]
