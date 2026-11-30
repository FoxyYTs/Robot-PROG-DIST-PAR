#!/usr/bin/env bash
# Maneja el carrito real: agente micro-ROS + cámara del ESP32 + detector + piloto.
#   PILOTO=ag|regla|vlm|hibrido|ninguno   (por defecto ag: órdenes por /ag/orden; ninguno = a mano con /car/command)
#   CAMARA_URL=http://<ip del ESP32>/capture
# El PC tiene que estar en la misma red que el ESP32 (hotspot) y dejar pasar UDP 8888.
set -e
cd "$(dirname "$0")"
docker rm -f uros-agent >/dev/null 2>&1 || true  # el agente suelto de las pruebas ocupa el puerto 8888
servicios="agente real mongo front"
case "${PILOTO:-ag}" in ag|vlm|hibrido) servicios="$servicios ollama" ;; esac
docker compose --profile real up $servicios
