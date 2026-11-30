#!/usr/bin/env bash
# Corre un comando ROS 2 dentro de la simulación, p. ej. ./ros.sh ros2 topic echo /car/distancia
docker exec -it sim-carrito bash -c "source /ros2_ws/install/setup.bash && $*"
