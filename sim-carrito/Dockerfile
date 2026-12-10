# © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
# Imagen del taller TurtleBot3 + lo que necesita el AG para GraphQL y Mongo
FROM hands-on-workshop-turtlebot-3-simulation-in-gazebo-ros2_humble_gazebo:latest
RUN apt-get update && apt-get install -y --no-install-recommends python3-pip && rm -rf /var/lib/apt/lists/* \
 && pip3 install --no-cache-dir 'strawberry-graphql[fastapi]==0.334.4' fastapi==0.162.5 'uvicorn[standard]==0.54.0' pymongo==4.18.3
# El plugin de pytest de anyio (viene con FastAPI) no funciona con el pytest viejo de Ubuntu 22.04
ENV PYTEST_ADDOPTS="-p no:anyio"
