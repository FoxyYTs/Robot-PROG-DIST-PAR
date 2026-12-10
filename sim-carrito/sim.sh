#!/usr/bin/env bash
# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Abre la sala en Gazebo junto con Ollama.
#   PILOTO=ag|regla|vlm|hibrido|ninguno   (ag por defecto: ./ros.sh ros2 topic pub --once /ag/orden std_msgs/String "{data: avanza}")
#   GROQ_API_KEY en .env para que el AG entienda órdenes de texto
#   Página de control: http://localhost:8081 · API del AG: http://127.0.0.1:8000/graphql (GraphiQL en el navegador); historial en Mongo (mongo-carrito)
#   MODELO=<modelo de Ollama>          GUI=false para correr sin ventana
set -e
cd "$(dirname "$0")"
xhost +local: >/dev/null
docker compose --profile sim up
