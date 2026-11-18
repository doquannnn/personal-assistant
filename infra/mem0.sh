#!/usr/bin/env bash
# Bật bộ nhớ dài hạn mem0 cho Hermes (plugin catalog, chế độ OSS), chạy kèm bộ nhớ có sẵn
# (USER.md / MEMORY.md vẫn bật). start.sh gọi mỗi lần bật stack; chạy lại không đổi gì thêm.
#
#   infra/mem0.sh          cài / kiểm tra plugin, cấu hình, model embedding
#   PA_MEM0=0 ./start.sh   bỏ qua bước này (không gỡ gì; tắt hẳn: memory.provider: '' trong
#                          ~/.hermes/config.yaml rồi ./dc up -d agent llm-proxy mcp)
#
# Làm gì, trong ~/.hermes (dữ liệu của bạn, nên chỉ thêm, không ghi đè thứ đã có):
#   1. `hermes plugins install mem0` (bản phải là HERMES_MEM0_PLUGIN trong versions.env)
#   2. vá sync_turn bằng infra/mem0/patch-queue.py: hàng đợi, không bỏ lượt nào
#   2b. nâng timeout client LLM của plugin 120 s -> 900 s (request /bg chờ chat rảnh)
#   2c. vá _backend.py bằng infra/mem0/patch-instructions.py: đưa oss.custom_instructions xuống mem0
#   2d. vá __init__.py bằng infra/mem0/patch-toggle.py: nút bật/tắt bộ nhớ theo hội thoại của app
#   2e. vá __init__.py bằng infra/mem0/patch-trash.py: mem0_delete / mem0_update của trợ lý vào thùng rác
#   3. thêm `qdrant-client` vào pyproject của plugin (Hermes dựng venv của plugin từ đó)
#   4. mem0.json nếu chưa có: LLM = llm-proxy /bg (tắt suy nghĩ, chờ chat rảnh), embedding =
#      service embed (llama-server bge-m3, API kiểu OpenAI), vector store = qdrant
#   4a. oss.embedder trong mem0.json luôn trỏ về service embed (bản cũ dùng ollama: tự đổi; vector
#      cũ dùng tiếp được, cùng model bge-m3, đo cosine >= 0,999 giữa bản F16 của Ollama và Q8_0)
#   4b. oss.custom_instructions trong mem0.json = infra/mem0/instructions.txt (chỉ lưu sự thật về
#      người dùng, không lưu thứ trợ lý tra cứu / giải thích). File rỗng = bỏ khoá. Đây là khoá duy
#      nhất script ghi đè trong mem0.json: sửa luật thì sửa file trong repo, không sửa mem0.json.
#   5. memory.provider: mem0 trong config.yaml nếu đang trống; `plugins enable mem0`
#   6. file model embedding (MEM0_EMBED_MODEL) trong ~/.local/share/personal-assistant/mem0/models:
#      chưa có thì lượng tử hoá Q8_0 từ bản F16 Ollama đã tải trước đây (vài giây, không cần mạng),
#      không có bản đó thì tải từ Hugging Face (ggml-org, ~635 MB, một lần)
# Kết quả đo: bench/RESULTS.md (bộ khó 36/36, bộ nhớ có sẵn 20/36).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/infra/lib.sh"
[[ "${1:-}" == -h || "${1:-}" == --help ]] && { usage "$0"; exit 0; }
[[ "${PA_MEM0:-1}" == 0 ]] && exit 0

H="${PA_HERMES_HOME:-$HOME/.hermes}"
P="$H/plugins/mem0"
ver() { sed -n "s/^$1=//p" "$ROOT/versions.env"; }
WANT="$(ver HERMES_MEM0_PLUGIN)"
EMBED="$(ver MEM0_EMBED_MODEL)"
MEM0_DIR="${PA_MEM0_DIR:-$HOME/.local/share/personal-assistant/mem0}"   # như ./dc
# embedding_dims phải có: plugin so nó với số chiều của collection qdrant; mem0 gửi kèm
# `dimensions` trong request, llama-server chấp nhận (đã thử với b12207).
EMBEDDER='{"provider": "openai", "config": {"model": "bge-m3", "api_key": "local", "openai_base_url": "http://embed:8091/v1", "embedding_dims": 1024}}'
hermes() { "$ROOT/dc" run --rm --no-deps -T agent "$@" 9>&-; }
changed=0   # phải dựng lại venv của plugin (plugins enable)
reload=0    # agent đang chạy phải khởi động lại mới nhận (mã plugin / mem0.json đổi)

if [[ ! -f "$P/plugin.yaml" ]]; then
  say "mem0: cài plugin $WANT…"
  hermes plugins install mem0 >/dev/null || die "mem0: cài plugin lỗi"
  changed=1
fi
HAVE="$(sed -n 's/^version: *//p' "$P/plugin.yaml")"
[[ "$HAVE" == "$WANT" ]] || warn "mem0: plugin là $HAVE, versions.env ghim $WANT — kiểm tra lại bản vá hàng đợi"

case "$(python3 "$ROOT/infra/mem0/patch-queue.py" "$P/__init__.py" 2>&1)" in
  patched*) changed=1 ;;
  "already patched") ;;
  *) warn "mem0: không vá được sync_turn — lượt nào đến khi lượt trước còn tách sự thật sẽ bị bỏ" ;;
esac

# Client LLM của plugin chờ 120 s: request /bg có thể bị llm-proxy giữ tới PA_BG_MAX_WAIT (300 s)
# rồi còn chờ lượt (một slot) — hết giờ là mất luôn lượt đó. Nâng lên 900 s (không cần dựng lại venv).
sed -i 's|base_url=self.config.openai_base_url\(.*\), timeout=120.0)|base_url=self.config.openai_base_url\1, timeout=900.0)|' "$P/_openai_llm.py"
grep -q 'timeout=900.0)' "$P/_openai_llm.py" || warn "mem0: không nâng được timeout của client LLM (_openai_llm.py khác bản 1.3.0)"

# Plugin dựng config mem0 chỉ từ vector_store / llm / embedder: khoá custom_instructions (luật tách
# sự thật, mục 4b) không tới được mem0 nếu không vá.
case "$(python3 "$ROOT/infra/mem0/patch-instructions.py" "$P/_backend.py" 2>&1)" in
  patched*) reload=1 ;;
  "already patched") ;;
  *) warn "mem0: không vá được _backend.py — mem0 sẽ lưu cả dữ kiện trợ lý tra cứu (thông số, giá…)" ;;
esac

# Nút bộ nhớ của app (từng hội thoại): pa-watch ghi cờ vào $H/pa-mem0-off/<id>, plugin bỏ qua
# recall / lưu / tool mem0 của hội thoại đó. USER.md / MEMORY.md không bị ảnh hưởng.
case "$(python3 "$ROOT/infra/mem0/patch-toggle.py" "$P/__init__.py" 2>&1)" in
  patched*) reload=1 ;;
  "already patched") ;;
  *) warn "mem0: không vá được __init__.py cho nút bật/tắt bộ nhớ — nút trên app sẽ không có tác dụng" ;;
esac

# Tool mem0_delete / mem0_update của trợ lý: lưu bản đầy đủ vào spool trước khi đổi, memkeep đưa vào thùng rác.
case "$(python3 "$ROOT/infra/mem0/patch-trash.py" "$P/__init__.py" 2>&1)" in
  patched*) reload=1 ;;
  "already patched") ;;
  *) warn "mem0: không vá được __init__.py cho thùng rác — ký ức trợ lý xoá qua chat sẽ không khôi phục được" ;;
esac

python3 - "$P/pyproject.toml" <<'PY' && changed=1 || true
import pathlib, sys
p = pathlib.Path(sys.argv[1]); s = p.read_text()
add = [d for name, d in (("qdrant-client", '"qdrant-client>=1.9,<2"'),) if f'"{name}' not in s]
if not add:
    sys.exit(1)
anchor = '    "httpx>=0.27,<1",\n'
if anchor not in s:
    sys.exit("pyproject của plugin mem0 khác bản 1.3.0")
p.write_text(s.replace(anchor, anchor + "    # pa (infra/mem0.sh): OSS với Qdrant server\n"
                       + "".join(f"    {d},\n" for d in add), 1))
PY

if [[ ! -f "$H/mem0.json" ]]; then
  # user_id cố định: app và Telegram dùng chung một bộ nhớ (một người dùng).
  cat > "$H/mem0.json" <<EOF
{
  "mode": "oss",
  "user_id": "pa-owner",
  "agent_id": "hermes",
  "sync_max_chars": 6000,
  "oss": {
    "llm": {"provider": "openai", "config": {"model": "local-model", "api_key": "local", "openai_base_url": "http://127.0.0.1:8080/bg/v1", "temperature": 0.1, "max_tokens": 2000}},
    "embedder": $EMBEDDER,
    "vector_store": {"provider": "qdrant", "config": {"host": "qdrant", "port": 6333, "collection_name": "hermes"}}
  }
}
EOF
  chmod 600 "$H/mem0.json"
  changed=1
fi

# Embedder: luôn là service embed (mem0.json tạo bởi bản cũ còn trỏ ollama).
python3 - "$H/mem0.json" "$EMBEDDER" <<'PY' && reload=1 || true
import json, pathlib, sys
p = pathlib.Path(sys.argv[1]); cfg = json.loads(p.read_text())
want = json.loads(sys.argv[2])
oss = cfg.setdefault("oss", {})
if oss.get("embedder") == want:
    sys.exit(1)
oss["embedder"] = want
p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
PY

# Luật tách sự thật: mem0.json theo file trong repo (so nội dung, giống thì không ghi).
python3 - "$H/mem0.json" "$ROOT/infra/mem0/instructions.txt" <<'PY' && reload=1 || true
import json, pathlib, sys
p = pathlib.Path(sys.argv[1]); cfg = json.loads(p.read_text())
want = pathlib.Path(sys.argv[2]).read_text().strip()
oss = cfg.setdefault("oss", {})
if (oss.get("custom_instructions") or "") == want:
    sys.exit(1)
if want:
    oss["custom_instructions"] = want
else:
    oss.pop("custom_instructions", None)
p.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n")
PY

# memory.provider: chỉ đặt khi đang trống (không đè provider khác bạn tự chọn).
python3 - "$H/config.yaml" <<'PY' && changed=1 || true
import pathlib, re, sys
p = pathlib.Path(sys.argv[1]); s = p.read_text()
m = re.search(r"(?m)^memory:\n((?:[ \t]+.*\n|\n)*)", s)
if not m:
    p.write_text(s.rstrip("\n") + "\n\nmemory:\n  provider: mem0\n"); sys.exit(0)
block = m.group(1)
cur = re.search(r"(?m)^  provider:[ \t]*(.*)$", block)
if cur and cur.group(1).strip().strip("'\"") not in ("", "null", "~"):
    sys.exit(1)  # already set (mem0 or something else)
if cur:
    new_block = block[:cur.start()] + "  provider: mem0" + block[cur.end():]
else:
    new_block = "  provider: mem0\n" + block
p.write_text(s[:m.start(1)] + new_block + s[m.end(1):])
PY

if (( changed )); then
  say "mem0: plugins enable (dựng venv của plugin)…"
  hermes plugins enable mem0 >/dev/null || die "mem0: plugins enable lỗi"
fi

# File model embedding cho service embed.
MODEL="$MEM0_DIR/models/$EMBED"
if [[ ! -s "$MODEL" ]]; then
  mkdir -p "$MEM0_DIR/models"
  # Bản F16 Ollama đã tải (blob lớn nhất trong kho của nó) → Q8_0 bằng llama-quantize của image pa-llm.
  OLD="$(find "$MEM0_DIR/ollama/models/blobs" -type f -size +500M -printf '%s %p\n' 2>/dev/null | sort -rn | head -1 | cut -d' ' -f2-)"
  if [[ -n "$OLD" ]]; then
    say "mem0: tạo $EMBED từ bản bge-m3 F16 đã có (vài giây)…"
    "$ROOT/dc" run --rm --no-deps -T --entrypoint /opt/llama/llama-quantize \
        -v "$OLD:/in.gguf:ro" -v "$MEM0_DIR/models:/out" embed /in.gguf "/out/$EMBED.part" Q8_0 4 >/dev/null 2>&1 9>&- \
      || warn "mem0: lượng tử hoá lỗi — chuyển sang tải"
  fi
  if [[ ! -s "$MODEL.part" ]]; then
    say "mem0: tải model embedding $EMBED (~635 MB, một lần)…"
    curl -fL --progress-bar -o "$MODEL.part" \
        "https://huggingface.co/ggml-org/bge-m3-Q8_0-GGUF/resolve/main/bge-m3-q8_0.gguf" \
      || { rm -f "$MODEL.part"; die "mem0: tải $EMBED lỗi"; }
  fi
  mv "$MODEL.part" "$MODEL"
fi
ok "mem0 sẵn sàng (plugin $HAVE, embedding $EMBED)"
if (( changed || reload )) && [[ -n "$("$ROOT/dc" ps -q --status running agent 2>/dev/null)" ]]; then
  warn "mem0: agent đang chạy bản cũ — nhận thay đổi bằng: ./dc restart agent"
fi
