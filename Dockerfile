# Headless Roblox place preview image. No GPU, no Roblox Studio, no cookie.
# The Open Cloud key is not baked in. Pass OPEN_CLOUD_API_KEY at runtime.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive \
    RUSTUDIO_NO_UPDATE_CHECK=1 \
    RUSTUDIO_STUDIO_DOWNLOAD_DIR=/opt/rustudio/studio \
    PATH=/opt/rustudio/bin:/usr/local/bin:${PATH} \
    CXX=g++-13 \
    CC=gcc-13

RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl tar gzip python3 zstd \
        mesa-vulkan-drivers libxkbcommon-x11-0 libgl1-mesa-dri \
        g++-13 gcc-13 xz-utils \
    && rm -rf /var/lib/apt/lists/*

COPY scripts/ /opt/roblox-linux-sandbox/scripts/
RUN bash /opt/roblox-linux-sandbox/scripts/bootstrap \
        --prefix /opt/rustudio \
        --skip-apt \
    && rustudio --help >/dev/null

WORKDIR /workspace
# Studio content and the rustudio binary live under /opt/rustudio.
# Fetch and publish still need OPEN_CLOUD_API_KEY in the environment.
