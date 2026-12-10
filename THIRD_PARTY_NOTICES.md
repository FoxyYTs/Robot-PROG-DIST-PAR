# Avisos de terceros

Las obras propias de este repositorio están cubiertas por [`LICENSE`](LICENSE). Las siguientes piezas son de otros autores. **No se incluyen aquí**: se descargan de sus fuentes originales al construir el proyecto.

| Componente | Titular | Licencia | Cómo se usa |
|---|---|---|---|
| ROS 2 Humble y `ros_gz` | Open Robotics y colaboradores | Apache 2.0 / BSD | Imagen Docker |
| Gazebo Fortress | Open Robotics | Apache 2.0 | Imagen Docker (simulación) |
| micro-ROS (`micro_ros_platformio`, `micro-ros-agent`) | micro-ROS | Apache 2.0 | PlatformIO / imagen Docker |
| Arduino core para ESP32 | Espressif Systems | LGPL 2.1 | PlatformIO |
| `esp32-camera` | Espressif Systems | Apache 2.0 | PlatformIO |
| OpenCV | OpenCV team | Apache 2.0 | Imagen Docker |
| FastAPI, Strawberry GraphQL | sus autores | MIT | `pip` |
| Uvicorn | Encode | BSD 3-Clause | `pip` |
| PyMongo | MongoDB, Inc. | Apache 2.0 | `pip` |
| Vue, Vite, `graphql-ws`, `graphql` | sus autores | MIT | `npm` |
| `@apollo/server` | Apollo Graph, Inc. | MIT | `npm` |
| `@apollo/gateway`, `@apollo/composition`, `@apollo/federation-internals` | Apollo Graph, Inc. | **Elastic License 2.0** | `npm` |
| nginx | F5 / nginx | BSD 2-Clause | Imagen Docker |
| MongoDB 7 | MongoDB, Inc. | SSPL v1 | Imagen Docker |
| Ollama | Ollama | MIT | Imagen Docker |
| `qwen3-vl:4b-instruct` | Alibaba Cloud (Qwen) | Apache 2.0 | Modelo descargado por Ollama |
| `qwen/qwen3.8-27b` | Alibaba Cloud (Qwen) | Servicio de Groq | API externa |

> Las versiones y licencias exactas de los paquetes de npm están en cada `package-lock.json`. Elastic License 2.0 y SSPL no son licencias de código abierto: restringen ofrecer esos programas como servicio a terceros.

## Ideas y ejemplos en que se basan algunas partes

- **Reconexión al agente** (`esp32-carrito/src/main.cpp`): patrón del ejemplo `micro-ros_reconnection_example` de micro-ROS (Apache 2.0).
- **API gateway** (`sim-carrito/gateway/index.js`): patrón de un taller del curso ING01206, basado en la documentación de Apollo Federation.
- **Imagen base de ROS** (`sim-carrito/Dockerfile`): la de un taller de TurtleBot3, construida en el equipo local. No se publica ni se redistribuye.
- **Arquitectura general** (agente central conectado a LLM, VLM, VLA, GraphQL, front y robot): propuesta por el docente del curso.

La canción del modo Wall-E **no se incluye**: tiene derechos de autor.
