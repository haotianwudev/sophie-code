# Serve Qwen4-35B-A3B with llama.cpp for SOPHIE (Windows).
#   $env:SOPHIE_GGUF   first file of the quant, e.g. C:\models\qwen4\UD-IQ3_S\Qwen4-35B-A3B-UD-IQ3_S-00001-of-00002.gguf
#   $env:LLAMA_SERVER  path to llama-server.exe (default: llama-server on PATH)
#   $env:SOPHIE_MMPROJ optional vision projector (mmproj-F16.gguf) so view_image can see pictures
# --fit sizes the GPU/CPU split to the card (1 GB margin); the MoE experts that do not fit spill to RAM.
# Sampling is sent by SOPHIE per request, so no sampling flags are needed here.
$server = if ($env:LLAMA_SERVER) { $env:LLAMA_SERVER } else { "llama-server" }
if (-not $env:SOPHIE_GGUF -or -not (Test-Path $env:SOPHIE_GGUF)) {
    Write-Host "Set SOPHIE_GGUF to the first .gguf file of the model (see docs/MANUAL.md)." -ForegroundColor Red
    exit 1
}
$ctx = if ($env:SOPHIE_NUM_CTX) { $env:SOPHIE_NUM_CTX } else { "32768" }
$vision = if ($env:SOPHIE_MMPROJ) { @("--mmproj", $env:SOPHIE_MMPROJ) } else { @() }
& $server -m $env:SOPHIE_GGUF @vision -c $ctx -fa on --fit on --fit-target 1024 --load-mode mmap --lazy-mode on `
    -ctk q8_0 -ctv q4_0 --host 127.0.0.1 --port 8080
