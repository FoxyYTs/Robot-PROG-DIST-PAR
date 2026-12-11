#!/usr/bin/env bash
# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Maneja el carrito real: agente micro-ROS + cámara del ESP32 + detector + piloto.
#   PILOTO=ag|regla|vlm|hibrido|ninguno   (por defecto ag: órdenes por /ag/orden; ninguno = a mano con /car/command)
#   CAMARA_URL=http://<ip del ESP32>/capture
#   CLAHE=true   posprocesado de contraste en la cámara (más claro con poca luz, pero más grano)
# El PC tiene que estar en la misma red que el ESP32 (hotspot) y dejar pasar UDP 8888.
set -e
cd "$(dirname "$0")"
docker rm -f uros-agent >/dev/null 2>&1 || true
# La IP del carrito cambia según la red (hotspot o casa): se busca por mDNS; CAMARA_URL manda si viene puesta
# Si el carrito aún no ha arrancado se le espera hasta ~30 s: sin eso quedaba la IP vieja y no había imagen
ip=
if [ -z "$CAMARA_URL" ]; then
  for _ in $(seq 15); do
    ip=$(timeout 5 getent ahostsv4 carrito.local | awk '{print $1; exit}') || true
    [ -n "$ip" ] && break
    echo "Buscando carrito.local..."
    sleep 2
  done
fi
[ -n "$ip" ] && export CAMARA_URL=http://$ip/capture
echo "Cámara: ${CAMARA_URL:-la del compose (10.67.6.252)}"  # el agente suelto de las pruebas ocupa el puerto 8888
servicios="agente real mongo gateway front"
case "${PILOTO:-ag}" in ag|vlm|hibrido) servicios="$servicios ollama" ;; esac
docker compose --profile real up $servicios
