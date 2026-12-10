// © 2026 José Andrés Daza Gallego. Todos los derechos reservados. Ver LICENSE.
// Carrito: ESP32-CAM AI Thinker + L298N, controlado por micro-ROS (/car/command, UInt8; publica /car/distancia)
// La imagen va por HTTP (GET /capture → JPEG 320x240): micro-ROS no está pensado para mensajes grandes
#include <Arduino.h>
#include <ArduinoOTA.h>
#include <esp_system.h>
#include <ESPmDNS.h>
#include <WiFiMulti.h>
#include <micro_ros_platformio.h>
#include <rcl/rcl.h>
#include <rclc/rclc.h>
#include <rclc/executor.h>
#include <std_msgs/msg/u_int8.h>
#include <sensor_msgs/msg/range.h>
#include "esp_camera.h"
#include "img_converters.h"
#include "esp_http_server.h"
#include "secrets.h"

#define RCOK(fn) { rcl_ret_t rc = fn; if (rc != RCL_RET_OK) { Serial.printf("Fallo en linea %d: %d\n", __LINE__, (int)rc); return false; } }
#define PING_MS 1000     // con el agente conectado, se le hace ping cada segundo
#define PING_FALLOS 3    // fallos seguidos para darlo por caído: un ping perdido en el hotspot no basta
#define PING_ESPERA_MS 250  // el hotspot tiene picos de 200-600 ms: con 100 ms reconectaba cada ~40 s sin caída real

// SD sin tarjeta: 13/14/15/2 son de la microSD. IN4 en GPIO2 para que el flash (GPIO4) no prenda con los motores.
const uint8_t IN_PINS[4] = {13, 14, 15, 2};  // IN1, IN2, IN3, IN4
#define LED_PIN 33       // rojo, activo en bajo
#define TIMEOUT_MS 500   // sin órdenes en este tiempo → ALTO
#define TRIG_PIN 4       // HC-SR04; el pulso de 10 µs casi no prende el flash
#define ECHO_PIN 12      // por divisor 1k/2k: baja los 5 V y deja en bajo este pin de arranque
#define DIST_MIN_CM 20   // más cerca que esto no se deja avanzar
#define MEDIR_MS 60      // el HC-SR04 pide ≥60 ms entre mediciones
// Velocidad (PWM en los IN; ENA/ENB siguen fijos a 5 V). En % del duty.
#define VEL_MAX 100      // adelante con camino libre
#define VEL_MIN 55       // menos que esto los TT a 8 V no arrancan (medir y ajustar)
#define VEL_GIRO 62      // giros en el sitio y atrás (70 era brusco; con el peso nuevo comprobar que arranca)
#define DIST_LENTO_CM 60 // desde aquí baja de VEL_MAX a VEL_MIN al acercarse a DIST_MIN_CM
#define PWM_HZ 1000
#define CURVA_INTERIOR 45  // % de la rueda interior en las curvas (5 y 6)
#define RAMPA_MS 150       // de 0 al duty pedido en este tiempo: arranque suave. Frenar es inmediato
#define PWM_CANAL0 2     // canales 2..5 (timers 1 y 2): el canal 0 / timer 0 es el XCLK de la cámara

// Fila = código (0 ALTO, 1 ADELANTE, 2 ATRÁS, 3 IZQUIERDA, 4 DERECHA, 5 CURVA_IZQ, 6 CURVA_DER); columnas IN1..IN4
// IN1/IN2 = motor izquierdo, IN3/IN4 = derecho. Las curvas avanzan con la rueda interior más lenta.
const uint8_t TABLA[7][4] = {
  {0, 0, 0, 0},
  {1, 0, 1, 0},
  {0, 1, 0, 1},
  {0, 1, 1, 0},
  {1, 0, 0, 1},
  {1, 0, 1, 0},
  {1, 0, 1, 0},
};
const char *NOMBRES[7] = {"ALTO", "ADELANTE", "ATRAS", "IZQUIERDA", "DERECHA", "CURVA_IZQ", "CURVA_DER"};
bool avanza(uint8_t cmd) { return cmd == 1 || cmd == 5 || cmd == 6; }

// Cámara OV3660 (pinout AI-Thinker; Y6 = 36, no 38)
camera_config_t cam = {
  .pin_pwdn = 32, .pin_reset = -1, .pin_xclk = 0, .pin_sccb_sda = 26, .pin_sccb_scl = 27,
  .pin_d7 = 35, .pin_d6 = 34, .pin_d5 = 39, .pin_d4 = 36, .pin_d3 = 21, .pin_d2 = 19, .pin_d1 = 18, .pin_d0 = 5,
  .pin_vsync = 25, .pin_href = 23, .pin_pclk = 22,
  // JPEG por hardware del sensor (sin frame2jpg): ~4 KB por frame y ~15 fps en el stream (30-nov).
  // Con 2 buffers + LATEST el sensor llena uno mientras se envía el otro. En agosto falló con otra config.
  .xclk_freq_hz = 20000000, .ledc_timer = LEDC_TIMER_0, .ledc_channel = LEDC_CHANNEL_0,
  .pixel_format = PIXFORMAT_JPEG,
  .frame_size = FRAMESIZE_QVGA, .jpeg_quality = 12, .fb_count = 2,
  .fb_location = CAMERA_FB_IN_PSRAM, .grab_mode = CAMERA_GRAB_LATEST,
};

uint32_t cam_ms = 0;     // captura + JPEG del último frame, se ve en /estado
uint32_t cam_fallos = 0;  // fb_get que devolvieron NULL

// Un frame en JPEG: el del sensor tal cual, o convertido por software si la cámara entrega YUV.
// Devuelve false si no hubo frame. Si *copia queda en true, el llamador hace free(*jpg).
bool tomar_jpeg(camera_fb_t **fb, uint8_t **jpg, size_t *len, bool *copia) {
  uint32_t t0 = millis();
  *fb = esp_camera_fb_get();
  if (!*fb) {
    cam_fallos++;
    return false;
  }
  *copia = (*fb)->format != PIXFORMAT_JPEG;
  if (*copia) {
    bool ok = frame2jpg(*fb, 80, jpg, len);
    esp_camera_fb_return(*fb);
    *fb = NULL;
    if (!ok) return false;
  } else {
    *jpg = (*fb)->buf;
    *len = (*fb)->len;
  }
  cam_ms = millis() - t0;
  return true;
}

void soltar_jpeg(camera_fb_t *fb, uint8_t *jpg, bool copia) {
  if (copia) free(jpg);
  else if (fb) esp_camera_fb_return(fb);
}

esp_err_t capture_handler(httpd_req_t *req) {
  camera_fb_t *fb;
  uint8_t *jpg = NULL;
  size_t len = 0;
  bool copia = false;
  if (!tomar_jpeg(&fb, &jpg, &len, &copia)) return httpd_resp_send_500(req);
  httpd_resp_set_type(req, "image/jpeg");
  esp_err_t res = httpd_resp_send(req, (const char *)jpg, len);
  soltar_jpeg(fb, jpg, copia);
  return res;
}

// Stream MJPEG (GET :81/stream): una sola conexión abierta, sin el saludo TCP de cada /capture.
// Va en un segundo servidor porque este handler no termina y bloquearía /estado y /capture.
#define LIMITE "frame"
float stream_fps = 0;

esp_err_t stream_handler(httpd_req_t *req) {
  httpd_resp_set_type(req, "multipart/x-mixed-replace;boundary=" LIMITE);
  httpd_resp_set_hdr(req, "Cache-Control", "no-cache");
  char cabecera[96];
  uint32_t frames = 0, t_ventana = millis();
  while (true) {
    camera_fb_t *fb;
    uint8_t *jpg = NULL;
    size_t len = 0;
    bool copia = false;
    if (!tomar_jpeg(&fb, &jpg, &len, &copia)) {
      delay(20);
      continue;
    }
    int n = snprintf(cabecera, sizeof cabecera, "\r\n--" LIMITE "\r\nContent-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n", len);
    esp_err_t res = httpd_resp_send_chunk(req, cabecera, n);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char *)jpg, len);
    soltar_jpeg(fb, jpg, copia);
    if (res != ESP_OK) break;  // el cliente se fue (o 5 s sin poder enviar)
    frames++;
    if (millis() - t_ventana >= 2000) {
      stream_fps = frames * 1000.0 / (millis() - t_ventana);
      frames = 0;
      t_ventana = millis();
    }
  }
  stream_fps = 0;
  return ESP_OK;
}

uint8_t actual = 0;
uint32_t ordenes = 0;  // órdenes recibidas por /car/command
float dist_cm = 999;
rcl_ret_t spin_rc = RCL_RET_OK;  // se ve en /estado: 900 = wait set inválido
// Reconexión (patrón del ejemplo micro-ros_reconnection_example): si el agente se cae, se frena,
// se destruyen las entidades y se vuelve a esperar al agente, sin reset
enum EstadoAgente { ESPERANDO, CONECTANDO, CONECTADO, DESCONECTADO } agente = ESPERANDO;
const char *NOMBRES_AGENTE[4] = {"esperando", "conectando", "conectado", "desconectado"};
uint32_t reconexiones = 0;

// Motivo del último arranque: distingue cortes de alimentación (BROWNOUT) de fallos del programa (PANIC, WDT)
const char *motivo_reinicio() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON: return "ENCENDIDO";
    case ESP_RST_SW: return "SOFTWARE";
    case ESP_RST_PANIC: return "PANIC";
    case ESP_RST_INT_WDT: case ESP_RST_TASK_WDT: case ESP_RST_WDT: return "WATCHDOG";
    case ESP_RST_BROWNOUT: return "BROWNOUT";
    case ESP_RST_EXT: return "RESET";
    default: return "OTRO";
  }
}

// Diagnóstico sin USB: GET /estado → orden actual, órdenes recibidas, distancia y duty de IN1..IN4
esp_err_t estado_handler(httpd_req_t *req) {
  char txt[300];
  snprintf(txt, sizeof txt, "orden=%u ordenes=%u dist_cm=%.0f spin_rc=%d duty=%u,%u,%u,%u uptime_s=%lu agente=%s reconexiones=%u"
           " cam_ms=%u cam_fallos=%u stream_fps=%.1f red=%s reinicio=%s\n",
           actual, ordenes, dist_cm, (int)spin_rc, ledcRead(2), ledcRead(3), ledcRead(4), ledcRead(5), millis() / 1000,
           NOMBRES_AGENTE[agente], reconexiones, cam_ms, cam_fallos, stream_fps, WiFi.SSID().c_str(), motivo_reinicio());
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, txt, HTTPD_RESP_USE_STRLEN);
}

bool iniciar_camara() {
  if (esp_camera_init(&cam) != ESP_OK) return false;
  sensor_t *s = esp_camera_sensor_get();
  s->set_reg(s, 0x3008, 0xFF, 0x00);  // el driver deja el OV3660 en power-down: sin esto fb_get siempre es NULL
  // Cámara montada de cabeza: solo vflip. El OV3660 ya sale espejado de fábrica, así que hmirror=1 lo dejaba al revés (probado 3-dic: objeto a la derecha salía a la izquierda)
  s->set_vflip(s, 1);
  s->set_hmirror(s, 0);
  // Poca luz (junto al piso) salía casi negro: la exposición no pasa de un frame, así que se gana con ganancia.
  // En el OV3660 set_gainceiling escribe el valor crudo (16 = 1x): el "128X" del enum (6) era <1x y oscurecía.
  // 1023 (~64x) deja que la ganancia automática suba con poca luz; brightness +1 aclara sin lavar la imagen.
  s->set_exposure_ctrl(s, 1);
  s->set_gain_ctrl(s, 1);
  s->set_gainceiling(s, (gainceiling_t)1023);
  s->set_brightness(s, 1);
  delay(100);
  return true;
}

void iniciar_http() {
  httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
  cfg.core_id = 0;  // la compresión JPEG en el core 0, lejos de loop() y su watchdog
  cfg.stack_size = 8192;
  httpd_handle_t srv = NULL;
  httpd_uri_t uri = {.uri = "/capture", .method = HTTP_GET, .handler = capture_handler};
  httpd_uri_t est = {.uri = "/estado", .method = HTTP_GET, .handler = estado_handler};
  if (httpd_start(&srv, &cfg) == ESP_OK) {
    httpd_register_uri_handler(srv, &uri);
    httpd_register_uri_handler(srv, &est);
  }
  httpd_config_t cfg2 = HTTPD_DEFAULT_CONFIG();
  cfg2.server_port = 81;
  cfg2.ctrl_port = cfg.ctrl_port + 1;  // cada servidor necesita su propio puerto de control
  cfg2.core_id = 0;
  cfg2.stack_size = 8192;
  cfg2.max_open_sockets = 2;  // un cliente de stream; los sockets del ESP32 (LWIP) son pocos
  httpd_handle_t srv2 = NULL;
  httpd_uri_t stream = {.uri = "/stream", .method = HTTP_GET, .handler = stream_handler};
  if (httpd_start(&srv2, &cfg2) == ESP_OK) httpd_register_uri_handler(srv2, &stream);
}

rcl_node_t node;
rcl_subscription_t sub_cmd;
rcl_publisher_t pub_dist;
rclc_support_t support;
rclc_executor_t executor;
rcl_allocator_t allocator;  // global: support y executor guardan un puntero a él (local en setup() quedaba colgando)
std_msgs__msg__UInt8 msg;
sensor_msgs__msg__Range rango;  // misma forma que /car/distancia en sim-carrito (puente.py)

unsigned long ultima_orden = 0;
unsigned long ultima_medicion = 0;
unsigned long ultimo_ping = 0;
int pings_fallidos = 0;
bool obstaculo = false;

float distancia_cm() {
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);
  unsigned long us = pulseIn(ECHO_PIN, HIGH, 6000);  // tope ~1 m para no frenar el loop
  return us ? us / 58.0 : 999;  // sin eco = nada cerca
}

// % de duty para la orden: adelante frena en rampa entre DIST_LENTO_CM y DIST_MIN_CM
int velocidad(uint8_t cmd) {
  if (!avanza(cmd)) return VEL_GIRO;
  if (dist_cm >= DIST_LENTO_CM) return VEL_MAX;
  return VEL_MIN + (VEL_MAX - VEL_MIN) * (dist_cm - DIST_MIN_CM) / (DIST_LENTO_CM - DIST_MIN_CM);
}

uint32_t duty_objetivo[4] = {0, 0, 0, 0};  // lo que pide la orden
uint32_t duty_actual[4] = {0, 0, 0, 0};    // lo que tiene el PWM: sube en rampa, baja de golpe

// loop() se bloquea hasta 250 ms en cada ping al agente: la rampa y el fin del pulso van en un esp_timer
SemaphoreHandle_t mutex_motores;  // aplicar() y tic_motores() corren en tareas distintas
uint32_t fin_pulso = 0;           // millis() en que se corta el pulso en curso; 0 = no hay

void aplicar_sin_mutex(uint8_t cmd) {
  if (cmd > 6) cmd = 0;  // código desconocido → ALTO
  if (avanza(cmd) && obstaculo) cmd = 0;  // freno local: ATRÁS y giros en el sitio sí se permiten para salir
  // IN en PWM y su pareja en 0: en la parte baja del ciclo el L298N frena el motor (IN1=IN2=0 con EN alto)
  uint32_t duty = 255 * velocidad(cmd) / 100;
  for (int i = 0; i < 4; i++) {
    uint32_t d = TABLA[cmd][i] ? duty : 0;
    if ((cmd == 5 && i == 0) || (cmd == 6 && i == 2)) d = d * CURVA_INTERIOR / 100;  // rueda interior
    duty_objetivo[i] = d;
    if (d < duty_actual[i]) {  // frenar o bajar es inmediato (y un cambio de sentido pasa por 0)
      duty_actual[i] = d;
      ledcWrite(PWM_CANAL0 + i, d);
    }
  }
  if (cmd != actual) Serial.printf("%s (%d)\n", NOMBRES[cmd], cmd);
  actual = cmd;
}

void aplicar(uint8_t cmd) {
  xSemaphoreTake(mutex_motores, portMAX_DELAY);
  aplicar_sin_mutex(cmd);
  xSemaphoreGive(mutex_motores);
}

// Byte de la orden: 3 bits bajos = código; 5 altos = duración en pasos de 50 ms (0 = hasta nueva orden).
// El pulso lo mide el ESP32: por WiFi el ALTO puede llegar tarde y el giro se alargaba.
void cmd_CBK(const void *msg_in) {
  static uint8_t anterior = 0;
  uint8_t b = ((const std_msgs__msg__UInt8 *)msg_in)->data;
  ultima_orden = millis();
  ordenes++;
  if ((b >> 3) && b == anterior) return;  // Linux republica a 5 Hz: el mismo pulso no se repite
  anterior = b;
  xSemaphoreTake(mutex_motores, portMAX_DELAY);
  fin_pulso = (b >> 3) ? max<uint32_t>(1, millis() + (b >> 3) * 50) : 0;
  aplicar_sin_mutex(b & 7);
  xSemaphoreGive(mutex_motores);
}

bool crear_entidades() {
  allocator = rcl_get_default_allocator();
  RCOK(rclc_support_init(&support, 0, NULL, &allocator));
  RCOK(rclc_node_init_default(&node, "carrito_node", "", &support));
  RCOK(rclc_subscription_init_best_effort(&sub_cmd, &node,
      ROSIDL_GET_MSG_TYPE_SUPPORT(std_msgs, msg, UInt8), "car/command"));
  RCOK(rclc_publisher_init_best_effort(&pub_dist, &node,
      ROSIDL_GET_MSG_TYPE_SUPPORT(sensor_msgs, msg, Range), "car/distancia"));
  RCOK(rclc_executor_init(&executor, &support.context, 1, &allocator));
  RCOK(rclc_executor_add_subscription(&executor, &sub_cmd, &msg, &cmd_CBK, ON_NEW_DATA));
  return true;
}

void destruir_entidades() {
  // Sesión con timeout 0: el agente ya no está, no esperar su respuesta al borrar cada entidad
  rmw_context_t *rmw = rcl_context_get_rmw_context(&support.context);
  (void)rmw_uros_set_context_entity_destroy_session_timeout(rmw, 0);
  (void)rcl_publisher_fini(&pub_dist, &node);
  (void)rcl_subscription_fini(&sub_cmd, &node);
  (void)rclc_executor_fini(&executor);
  (void)rcl_node_fini(&node);
  (void)rclc_support_fini(&support);
}

void atender_agente() {
  switch (agente) {
    case ESPERANDO:
      if (millis() - ultimo_ping >= 500) {
        ultimo_ping = millis();
        digitalWrite(LED_PIN, !digitalRead(LED_PIN));  // parpadeo = buscando al agente
        if (rmw_uros_ping_agent(100, 1) == RMW_RET_OK) agente = CONECTANDO;
      }
      break;
    case CONECTANDO:
      agente = crear_entidades() ? CONECTADO : ESPERANDO;
      if (agente == ESPERANDO) destruir_entidades();
      else {
        digitalWrite(LED_PIN, HIGH);
        pings_fallidos = 0;
        Serial.println("Agente conectado");
      }
      break;
    case CONECTADO:
      if (millis() - ultimo_ping >= PING_MS) {
        ultimo_ping = millis();
        pings_fallidos = rmw_uros_ping_agent(PING_ESPERA_MS, 1) == RMW_RET_OK ? 0 : pings_fallidos + 1;
        if (pings_fallidos >= PING_FALLOS) {
          agente = DESCONECTADO;
          break;
        }
      }
      spin_rc = rclc_executor_spin_some(&executor, RCL_MS_TO_NS(20));
      break;
    case DESCONECTADO:
      aplicar(0);  // sin agente no llegan órdenes; el watchdog también frenaría, pero no hay por qué esperarlo
      destruir_entidades();
      reconexiones++;
      Serial.println("Agente perdido: reconectando");
      agente = ESPERANDO;
      break;
  }
}

// Se conecta a la primera red de REDES que esté disponible y devuelve cuál fue
const Red *conectar_wifi() {
  WiFiMulti multi;
  for (const Red &r : REDES) multi.addAP(r.ssid, r.pass);
  while (multi.run() != WL_CONNECTED) {
    digitalWrite(LED_PIN, !digitalRead(LED_PIN));
    delay(500);
  }
  for (const Red &r : REDES)
    if (WiFi.SSID() == r.ssid) return &r;
  return &REDES[0];
}

bool en_mi_subred(IPAddress ip) {
  uint32_t m = WiFi.subnetMask();
  return ip != IPAddress() && ((uint32_t)ip & m) == ((uint32_t)WiFi.localIP() & m);
}

// IP del PC con el agente: la fija de la red si la tiene (mDNS no se autentica: cualquiera en la red
// podría anunciarse como el PC y tomar el control), si no, por mDNS. mDNS se descarta si responde
// con una IP de otra subred (el PC también anuncia las de Docker).
IPAddress buscar_agente(const Red *red) {
  MDNS.begin("carrito");
  if (red->agente != IPAddress()) return red->agente;
  while (true) {
    IPAddress ip = MDNS.queryHost(AGENT_HOST, 1500);
    if (en_mi_subred(ip)) return ip;
    digitalWrite(LED_PIN, !digitalRead(LED_PIN));  // seguir buscando el PC
  }
}

// Cada 10 ms: corta el pulso vencido y acerca el duty de cada IN a su objetivo, de 0 a 255 en RAMPA_MS
void tic_motores(void *) {
  if (xSemaphoreTake(mutex_motores, 0) != pdTRUE) return;  // ocupado: será en el tic siguiente
  if (fin_pulso && (int32_t)(millis() - fin_pulso) >= 0) {
    fin_pulso = 0;
    aplicar_sin_mutex(0);
  }
  const uint32_t paso = 255 * 10 / RAMPA_MS + 1;
  for (int i = 0; i < 4; i++) {
    if (duty_actual[i] < duty_objetivo[i]) {
      duty_actual[i] = min(duty_objetivo[i], duty_actual[i] + paso);
      ledcWrite(PWM_CANAL0 + i, duty_actual[i]);
    }
  }
  xSemaphoreGive(mutex_motores);
}

void setup() {
  mutex_motores = xSemaphoreCreateMutex();
  // Primero los pines en bajo: 14/15 pueden moverse durante el arranque
  for (int i = 0; i < 4; i++) {
    pinMode(IN_PINS[i], OUTPUT);
    digitalWrite(IN_PINS[i], LOW);
    ledcSetup(PWM_CANAL0 + i, PWM_HZ, 8);
    ledcAttachPin(IN_PINS[i], PWM_CANAL0 + i);
    ledcWrite(PWM_CANAL0 + i, 0);
  }
  pinMode(TRIG_PIN, OUTPUT);
  digitalWrite(TRIG_PIN, LOW);
  pinMode(ECHO_PIN, INPUT);
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, HIGH);
  Serial.begin(115200);
  bool camara = iniciar_camara();  // antes del WiFi; sin cámara el carrito igual maneja
  Serial.println(camara ? "Camara OK" : "Camara FALLO");

  const Red *red = conectar_wifi();
  IPAddress ip_agente = buscar_agente(red);
  set_microros_wifi_transports((char *)red->ssid, (char *)red->pass, ip_agente, AGENT_PORT);
  WiFi.setSleep(false);  // con el hotspot del celular el ping baja de ~200 a ~80 ms
  Serial.printf("WiFi %s, IP %s, agente en %s. Esperando agente...\n", red->ssid,
                WiFi.localIP().toString().c_str(), ip_agente.toString().c_str());
  if (camara) iniciar_http();
  // OTA: pio run -e ota -t upload. Atiende siempre, también mientras busca el agente
  ArduinoOTA.setHostname("carrito");
  ArduinoOTA.setPassword(OTA_PASS);
  ArduinoOTA.onStart([]() { aplicar(0); Serial.println("OTA: actualizando"); });  // handle() bloquea: motores quietos
  // ECHO está en GPIO12, pin de arranque: si sigue en alto al reiniciar (medición a medias), la flash
  // queda a 1,8 V y el ESP32 no arranca hasta cortar la corriente. Se reinicia recién con ECHO en bajo.
  ArduinoOTA.setRebootOnSuccess(false);
  ArduinoOTA.onEnd([]() {
    for (int intento = 0; intento < 3 && digitalRead(ECHO_PIN) == HIGH; intento++) {
      unsigned long t0 = millis();
      while (digitalRead(ECHO_PIN) == HIGH && millis() - t0 < 300) delay(1);
      if (digitalRead(ECHO_PIN) == HIGH) {  // algunos HC-SR04 clonados se quedan en alto sin eco: un disparo los suelta
        digitalWrite(TRIG_PIN, HIGH);
        delayMicroseconds(10);
        digitalWrite(TRIG_PIN, LOW);
      }
    }
    Serial.printf("OTA lista, ECHO=%d: reiniciando\n", digitalRead(ECHO_PIN));
    delay(50);
    ESP.restart();
  });
  ArduinoOTA.begin();
  rango.header.frame_id.data = (char *)"ultrasonido";
  rango.header.frame_id.size = strlen(rango.header.frame_id.data);
  rango.header.frame_id.capacity = rango.header.frame_id.size + 1;
  rango.radiation_type = sensor_msgs__msg__Range__ULTRASOUND;
  rango.field_of_view = 0.26;
  rango.min_range = 0.02;
  rango.max_range = 1.03;  // tope de pulseIn(…, 6000)
  const esp_timer_create_args_t tic = {.callback = tic_motores, .name = "motores"};
  esp_timer_handle_t timer;
  ESP_ERROR_CHECK(esp_timer_create(&tic, &timer));
  ESP_ERROR_CHECK(esp_timer_start_periodic(timer, 10000));
  Serial.println("Setup completo");
}

void loop() {
  ArduinoOTA.handle();
  atender_agente();
  // Watchdog: el lado Linux debe republicar la orden (p. ej. 5 Hz) para seguir moviéndose
  if (actual != 0 && millis() - ultima_orden > TIMEOUT_MS) aplicar(0);
  if (millis() - ultima_medicion >= MEDIR_MS) {
    ultima_medicion = millis();
    float d = dist_cm = distancia_cm();
    if ((d < DIST_MIN_CM) != obstaculo) Serial.printf(d < DIST_MIN_CM ? "Obstaculo a %.0f cm\n" : "Camino libre\n", d);
    obstaculo = d < DIST_MIN_CM;
    xSemaphoreTake(mutex_motores, portMAX_DELAY);  // leer y aplicar juntos: si no, podría revivir un pulso recién cortado
    if (avanza(actual)) aplicar_sin_mutex(actual);  // recalcula la velocidad por distancia (o frena si ya hay obstáculo)
    xSemaphoreGive(mutex_motores);
    rango.range = d >= 999 ? INFINITY : d / 100;  // REP 117: +inf = nada en rango
    if (agente == CONECTADO) rcl_publish(&pub_dist, &rango, NULL);
  }
}
