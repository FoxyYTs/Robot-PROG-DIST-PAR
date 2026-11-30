#!/usr/bin/env bash
# Abre la sala en Gazebo junto con Ollama.
#   PILOTO=regla|vlm|hibrido|ninguno   (ninguno = manejo a mano con /car/command)
#   MODELO=<modelo de Ollama>          GUI=false para correr sin ventana
set -e
cd "$(dirname "$0")"
xhost +local: >/dev/null
docker compose --profile sim up
