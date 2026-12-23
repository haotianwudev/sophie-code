#!/usr/bin/env sh
# Serve Qwen4-35B-A3B with llama.cpp for SOPHIE (Linux/macOS).
#   SOPHIE_GGUF   first file of the quant, e.g. ~/models/qwen4/UD-IQ3_S/Qwen4-35B-A3B-UD-IQ3_S-00001-of-00002.gguf
#   LLAMA_SERVER  path to llama-server (default: llama-server on PATH)
#   SOPHIE_MMPROJ optional vision projector (mmproj-F16.gguf) so view_image can see pictures
# --fit sizes the GPU/CPU split to the card (1 GB margin); the MoE experts that do not fit spill to RAM.
# Sampling is sent by SOPHIE per request, so no sampling flags are needed here.
set -e
: "${SOPHIE_GGUF:?set SOPHIE_GGUF to the first .gguf file of the model (see docs/MANUAL.md)}"
exec "${LLAMA_SERVER:-llama-server}" -m "$SOPHIE_GGUF" ${SOPHIE_MMPROJ:+--mmproj "$SOPHIE_MMPROJ"} -c "${SOPHIE_NUM_CTX:-32768}" -fa on \
    --fit on --fit-target 1024 --load-mode mmap --lazy-mode on \
    -ctk q8_0 -ctv q4_0 --host 127.0.0.1 --port 8080
