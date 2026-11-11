# syntax=docker/dockerfile:1
# llama-server (Vulkan) đúng bản LLAMA_CPP_VERSION: cùng file nhị phân phát hành mà bản chạy
# trên máy đang dùng (image chính chủ ghcr.io/ggml-org/llama.cpp không có tag cho mọi bản build).
# Nền Ubuntu trùng bản của máy để driver Vulkan (Mesa RADV) trong container khớp kernel/driver ngoài.
# Build context = gốc repo. GPU vào container qua /dev/dri (xem service llm trong compose.yaml).
ARG UBUNTU_VERSION=26.04
FROM ubuntu:${UBUNTU_VERSION}
ARG LLAMA_CPP_VERSION
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl libgomp1 libvulkan1 mesa-vulkan-drivers openssl \
    && rm -rf /var/lib/apt/lists/*
RUN mkdir -p /opt/llama \
    && curl -fsSL "https://github.com/ggml-org/llama.cpp/releases/download/${LLAMA_CPP_VERSION}/llama-${LLAMA_CPP_VERSION}-bin-ubuntu-vulkan-x64.tar.gz" \
       | tar -xz -C /opt/llama --strip-components=1 \
    && /opt/llama/llama-server --version
COPY infra/llama-server.sh /pa/infra/llama-server.sh
COPY infra/chat-templates /pa/infra/chat-templates
ENV LLAMA_DIR=/opt/llama HOST=0.0.0.0 PORT=8090 HOME=/tmp
EXPOSE 8090
HEALTHCHECK --interval=5s --timeout=3s --start-period=300s --retries=3 \
  CMD curl -sf -o /dev/null http://127.0.0.1:8090/health || exit 1
ENTRYPOINT ["/pa/infra/llama-server.sh"]
