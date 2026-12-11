# Carrito con agente central (AG) — Programación Distribuida y Paralela (PCJIC, 2026-2)

**© 2026 José Andrés Daza Gallego. Todos los derechos reservados.** El código se puede ver, pero no es de código abierto: ver [LICENSE](LICENSE) y [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

**Informe:** [informe/informe_es.pdf](informe/informe_es.pdf)

Proyecto del Parcial II (sustentación 10/12/2026): un carrito con ESP32-CAM que se maneja con lenguaje natural. Un **agente central (AG)** coordina un LLM, un VLM/VLA, una API GraphQL federada detrás de un **API gateway**, una página web y el robot (micro-ROS por WiFi). Funciona igual en la simulación (Gazebo) y con el carrito real.

```
Navegador ─► nginx :8081 ─► /graphql ─► API gateway (Apollo Federation) :4000
                    │                     ├─ subgrafo robot     :8000  (AG: estado, misiones, movimiento)
                    │                     ├─ subgrafo lenguaje  :8001  (LLM Groq: interpretar frases)
                    │                     └─ subgrafo visión    :8002  (VLM qwen3-vl: describir lo que ve)
                    └─ /graphql-ws ─► AG :8000 (subscriptions)
AG ─ /car/command (UInt8, 5 Hz) ─► micro-ROS agent (UDP 8888) ─► ESP32 ─► L298N + motores
ESP32 ─ /car/distancia ─► AG · cámara: stream MJPEG :81 ─► camara_esp32 ─► /car/image_raw ─► detector / localizador / pilotos
```

## Carpetas
| Carpeta | Qué es |
|---|---|
| `esp32-carrito/` | Firmware PlatformIO (ESP32-CAM AI Thinker, OV3660): micro-ROS, motores por PWM, HC-SR04 con freno a 20 cm, watchdog de 500 ms, cámara (JPEG por hardware, `/capture`, stream `:81/stream`), `/estado`, OTA, reconexión al agente y dos redes WiFi. `carcasa/`: soporte impreso (FreeCAD) |
| `sim-carrito/` | Todo el lado del PC en Docker: Gazebo, ROS 2 Humble, AG, pilotos, servicios, gateway, front, Mongo y Ollama |
| `sim-carrito/ros2_ws/src/carrito_ag` | AG (`ag.py`: árbitro, misiones), API del subgrafo robot (`api.py`), LLM (`llm.py`), subgrafos `lenguaje.py` y `vision.py`, servidor común `web.py` |
| `sim-carrito/ros2_ws/src/carrito_sim` | Mundo de Gazebo, `puente.py` (ESP32 virtual), `detector.py` (color calibrable + ArUco), `seguidor.py` (piloto `regla`), `camara_esp32.py` |
| `sim-carrito/ros2_ws/src/carrito_vlm` | Cliente de Ollama (`vlm.py`), pilotos `hibrido.py` (VLM) y `piloto.py` (VLA), `localizador.py` (cualquier objeto: mira con el VLM y avanza a pasos cortos), evaluaciones |
| `sim-carrito/gateway/` | API gateway Apollo Federation (Node) |
| `sim-carrito/frontend/` | Página de control (Vue 3 + nginx) |
| `informe/` | Informe del proyecto (LaTeX y PDF) |

## Cómo correrlo
Requisitos: Docker con GPU NVIDIA (para Ollama), la imagen base de ROS 2 + Gazebo que usa `sim-carrito/Dockerfile` (se construye aparte, no está publicada), y `sim-carrito/.env` (fuera de git) con `GROQ_API_KEY=...`.

```bash
cd sim-carrito
./sim.sh      # simulación (Gazebo); GUI=false para sin ventana
./real.sh     # carrito real: el PC y el ESP32 en la misma red
```
Página de control: **http://localhost:8081** (solo desde este PC). Sandbox del gateway: http://localhost:4000. Tras `./real.sh`, esperar ~10 s antes de la primera orden (descubrimiento DDS).

Variables útiles: `PILOTO=ag|regla|vlm|hibrido|ninguno` (por defecto `ag`), `CAMARA_URL=http://<ip>/capture` (`real.sh` la busca sola por mDNS en `carrito.local`), `CLAHE=true` (posprocesado de contraste, apagado por defecto), `MODELO=<modelo de Ollama>`.

## Puertos
| Puerto | Servicio | Acceso |
|---|---|---|
| 8081 | Front (nginx) | 127.0.0.1 |
| 4000 | API gateway | 127.0.0.1, Host y Origin filtrados |
| 8000 / 8001 / 8002 | Subgrafos robot / lenguaje / visión | 127.0.0.1, Host y Origin filtrados |
| 27017 | MongoDB (historial) | 127.0.0.1 |
| 11434 | Ollama (qwen3-vl:4b-instruct) | 127.0.0.1 |
| UDP 8888 | micro-ROS agent | red del carrito (ufw) |
| TCP 3233 | OTA (espota) | red del carrito (ufw) |
| ESP32 :80 / :81 | `/estado`, `/capture` / `/stream` | red del carrito |

## Qué se le puede decir
- "avanza un poco", "gira a la izquierda 2 segundos", "para" → movimiento directo (máx. 3 s).
- "busca la pelota roja" → misión a un objetivo fijo (color o ArUco).
- "quiero cepillarme los dientes" / "voy a dormir" / "quiero ver televisión" → baño / dormitorio / sala.
- "acércate a la caneca" → cualquier objeto: el VLM lo ubica, el carrito da un paso corto y vuelve a mirar hasta llegar.
- "¿qué ves?" → descripción de la cámara con el VLM.

Códigos de `/car/command` (3 bits): 0 ALTO `000` · 1 ADELANTE `001` · 2 ATRÁS `010` · 3 IZQUIERDA `011` · 4 DERECHA `100` · 5 CURVA_IZQ `101` · 6 CURVA_DER `110`. Las curvas avanzan con la rueda interior al 45 %; el firmware arranca en rampa (150 ms) y frena al instante. Los 5 bits altos del byte son la duración del paso (× 50 ms; 0 = continuo): p. ej. 44 = DERECHA durante 250 ms, y la mide el ESP32.

Seguridad: ningún modelo mueve el carrito directo. El LLM devuelve una intención de una lista cerrada que se valida en Python; el AG es el único que publica `/car/command`; sin órdenes por 500 ms el firmware frena solo.

## Firmware
```bash
cd esp32-carrito
pio run -e esp32cam -t upload   # por USB (placa MB)
pio run -e ota -t upload        # por WiFi a carrito.local; esperar ~15 s entre OTAs
```
`include/secrets.h` y `secrets.ini` (fuera de git): redes WiFi (`REDES`: SSID, clave, IP del PC con el agente o mDNS), nombre del PC (`AGENT_HOST`) y contraseña de OTA (la misma en los dos archivos).

## Pruebas
```bash
cd sim-carrito
docker run --rm --user 1000:1000 -e HOME=/tmp -v ./ros2_ws:/ros2_ws -w /ros2_ws carrito-ros:latest bash -c \
  "source /opt/ros/humble/setup.bash && colcon build --symlink-install && source install/setup.bash && \
   python3 -m pytest -q src/carrito_ag/test src/carrito_sim/test src/carrito_vlm/test"
```

## Detección en el sitio
- **Colores:** en la página, poner el objeto en el centro de la cámara y tocar "Calibrar el color con lo que ve la cámara" (se guarda en `sim-carrito/ros2_ws/calibracion_colores.json`, fuera de git).
- **ArUco** (`DICT_4X4_50`): 1 baño, 2 dormitorio, 3 sala, impresos de 10 cm. Si se ve el marcador del objetivo, manda sobre el color.

## Documentación
Arquitectura, decisiones, pruebas y resultados: [informe/informe_es.pdf](informe/informe_es.pdf).
