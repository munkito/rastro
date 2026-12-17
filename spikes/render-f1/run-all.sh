#!/usr/bin/env bash
# Reproduce todas las medidas del ADR (≈25 min). Requiere los dos servidores de Vite (puertos 5199 y 5198).
cd "$(dirname "$0")"
S=${SECONDS_PER_SCENARIO:-10}
AUTO='{"noRefreshLOD":true,"iconsAlways":true}'
node run.mjs sigma4 --gputimer --opts "$AUTO" --seconds $S --interactive --shots shots --out results/sigma4-auto.json
node run.mjs sigma4 --gputimer --opts '{}' --seconds $S --out results/sigma4-lod.json
node run.mjs sigma4 --gputimer --opts '{"noRefreshLOD":true,"iconsAlways":true,"edgeFrac":0.25}' --seconds $S --scen full,mid,near --out results/sigma4-auto-edges25.json
node run.mjs sigma3 --port 5198 --gputimer --opts '{"noRefreshLOD":true}' --seconds $S --interactive --shots shots --out results/sigma3-auto.json
node run.mjs sigma3 --port 5198 --gputimer --opts '{}' --seconds $S --out results/sigma3-lod.json
node run.mjs sigma4 --headed --gputimer --opts "$AUTO" --seconds $S --interactive --out results/sigma4-auto-headed.json
node run.mjs sigma4 --angle vulkan --gputimer --opts "$AUTO" --seconds $S --out results/sigma4-auto-vulkan.json
