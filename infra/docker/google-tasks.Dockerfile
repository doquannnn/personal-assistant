# syntax=docker/dockerfile:1
# MCP server Google Tasks (mcp_servers/google-tasks, TypeScript). Build context = gốc repo.
# Node >= 23.6 chạy thẳng file .ts (type stripping), không có bước build. Phiên bản: NODE_VERSION
# trong versions.env; gói npm khoá bằng package-lock.json (`npm ci` từ chối khi lock lệch).
ARG NODE_VERSION
FROM node:${NODE_VERSION}-slim
WORKDIR /app
COPY mcp_servers/google-tasks/package.json mcp_servers/google-tasks/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --omit=dev --no-audit --no-fund
COPY mcp_servers/google-tasks/src ./src
COPY mcp_servers/google-tasks/scripts ./scripts
COPY mcp_servers/google-tasks/test ./test
# Chỉ nghe loopback của network namespace của agent (compose: network_mode service:agent).
ENV HOST=127.0.0.1 PORT=8730 TZ=Asia/Ho_Chi_Minh NODE_ENV=production
# Image node có sẵn user `node`; compose chạy bằng uid của máy để đọc file đăng nhập (chmod 600).
USER node
CMD ["node", "src/server.ts", "--http"]
