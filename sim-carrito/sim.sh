#!/usr/bin/env bash
# Abre la sala en Gazebo junto con Ollama.
#   PILOTO=ag|regla|vlm|hibrido|ninguno   (ag por defecto: ./ros.sh ros2 topic pub --once /ag/orden std_msgs/String "{data: avanza}")
#   GROQ_API_KEY en .env para que el AG entienda órdenes de texto
#   MODELO=<modelo de Ollama>          GUI=false para correr sin ventana
set -e
cd "$(dirname "$0")"
xhost +local: >/dev/null
docker compose --profile sim up
