#!/usr/bin/env bash
# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Corre un comando ROS 2 dentro de la simulación, p. ej. ./ros.sh ros2 topic echo /car/distancia
docker exec -it sim-carrito bash -c "source /ros2_ws/install/setup.bash && $*"
