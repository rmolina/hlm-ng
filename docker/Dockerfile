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

FROM weather AS notices
RUN tar -xOzf /opt/noaa/*.tar.gz --wildcards --no-wildcards-match-slash 'ngen-forcing-*/LICENSE' > /build/LICENSE

FROM tools AS pet
COPY examples/clear-creek/pet/ pet/
RUN ./pet/build.sh /build/patched

FROM tools AS inputs
COPY examples/clear-creek/data/ data/
RUN ./data/unpack.sh /build/case

FROM tools AS packages
COPY packages/ packages/
RUN set -e; for project in hlm-ng hlm-models; do \
        cd "/build/packages/$project"; \
        python3 -m hatchling build -t wheel; \
        python3 -m zipfile -e dist/*.whl /build/site; \
    done

FROM awiciroh/ciroh-ngen-image@sha256:d5ee1a6c15c025f9be2f9ce140dd9cdc2e933bc30f531a41f180d45b15c8ab17
# Replace the target of NGIAB's existing libpetbmi.so symlink. Check it
# through the same loader path as the realization on the runtime system.
COPY --from=pet /build/patched/libpetbmi.so /dmod/shared_libs/libpetbmi.so.1.0.0
COPY --from=pet /build/patched/check /build/pet/test-config.txt /opt/pet/
RUN LD_LIBRARY_PATH=/dmod/shared_libs /opt/pet/check /opt/pet/test-config.txt
COPY --from=packages /build/site/ /ngen/.venv/lib/python3.11/site-packages/
RUN /ngen/.venv/bin/python -c 'from hlm_models.model252 import BmiHlm252; from hlm_models.model400 import BmiHlm400'
COPY --from=inputs /build/case/ /case/data/
COPY --from=weather /opt/noaa/engine/ /opt/noaa/engine/
COPY --from=weather /opt/noaa/NextGen_Forcings_Engine_BMI/ /opt/noaa/NextGen_Forcings_Engine_BMI/
COPY examples/clear-creek/*.py examples/clear-creek/nextgen.sh examples/clear-creek/realization.json /example/
COPY examples/clear-creek/noaa/runtime.sh /example/noaa/
COPY examples/clear-creek/troute.yaml /case/
COPY --from=notices /build/LICENSE /opt/noaa/LICENSE
COPY --from=pet /build/patched/source/LICENSE /build/pet/restore-height.patch /opt/pet/
COPY examples/clear-creek/data/README.md /case/data/README.md
COPY docker/entrypoint.sh /usr/local/bin/hlm-ng
RUN mkdir /results && chown 1000:1000 /results && ln -s /results /case/outputs
ENV HOME=/tmp PYTHONPATH=/example PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
WORKDIR /case
USER 1000:1000
RUN --network=none /usr/local/bin/hlm-ng clear-creek --check
ENTRYPOINT ["/usr/local/bin/hlm-ng"]
CMD ["clear-creek"]
