// Carrito: ESP32-CAM AI Thinker + L298N, controlado por micro-ROS (/car/command, UInt8; publica /car/distancia)
// La imagen va por HTTP (GET /capture → JPEG 320x240): micro-ROS no está pensado para mensajes grandes
#include <Arduino.h>
#include <ArduinoOTA.h>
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

#define RCCHECK(fn) { rcl_ret_t rc = fn; if (rc != RCL_RET_OK) { \
    Serial.printf("Fallo en linea %d: %d\n", __LINE__, (int)rc); while (1) { ArduinoOTA.handle(); delay(100); } } }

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
#define VEL_GIRO 70      // giros y atrás
#define DIST_LENTO_CM 60 // desde aquí baja de VEL_MAX a VEL_MIN al acercarse a DIST_MIN_CM
#define PWM_HZ 1000
#define PWM_CANAL0 2     // canales 2..5 (timers 1 y 2): el canal 0 / timer 0 es el XCLK de la cámara

// Fila = código (0 ALTO, 1 ADELANTE, 2 ATRÁS, 3 IZQUIERDA, 4 DERECHA); columnas IN1..IN4
const uint8_t TABLA[5][4] = {
  {0, 0, 0, 0},
  {1, 0, 1, 0},
  {0, 1, 0, 1},
  {0, 1, 1, 0},
  {1, 0, 0, 1},
};
const char *NOMBRES[5] = {"ALTO", "ADELANTE", "ATRAS", "IZQUIERDA", "DERECHA"};

// Cámara OV3660 (pinout AI-Thinker; Y6 = 36, no 38)
camera_config_t cam = {
  .pin_pwdn = 32, .pin_reset = -1, .pin_xclk = 0, .pin_sccb_sda = 26, .pin_sccb_scl = 27,
  .pin_d7 = 35, .pin_d6 = 34, .pin_d5 = 39, .pin_d4 = 36, .pin_d3 = 21, .pin_d2 = 19, .pin_d1 = 18, .pin_d0 = 5,
  .pin_vsync = 25, .pin_href = 23, .pin_pclk = 22,
  .xclk_freq_hz = 20000000, .ledc_timer = LEDC_TIMER_0, .ledc_channel = LEDC_CHANNEL_0,
  .pixel_format = PIXFORMAT_YUV422,  // el encoder JPEG por hardware del OV3660 no entrega frames
  .frame_size = FRAMESIZE_QVGA, .jpeg_quality = 12, .fb_count = 2,
  .fb_location = CAMERA_FB_IN_PSRAM, .grab_mode = CAMERA_GRAB_LATEST,
};

esp_err_t capture_handler(httpd_req_t *req) {
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) return httpd_resp_send_500(req);
  uint8_t *jpg = NULL;
  size_t len = 0;
  bool ok = frame2jpg(fb, 80, &jpg, &len);
  esp_camera_fb_return(fb);
  if (!ok) return httpd_resp_send_500(req);
  httpd_resp_set_type(req, "image/jpeg");
  esp_err_t res = httpd_resp_send(req, (const char *)jpg, len);
  free(jpg);
  return res;
}

uint8_t actual = 0;
uint32_t ordenes = 0;  // órdenes recibidas por /car/command
float dist_cm = 999;
rcl_ret_t spin_rc = RCL_RET_OK;  // se ve en /estado: 900 = wait set inválido

// Diagnóstico sin USB: GET /estado → orden actual, órdenes recibidas, distancia y duty de IN1..IN4
esp_err_t estado_handler(httpd_req_t *req) {
  char txt[160];
  snprintf(txt, sizeof txt, "orden=%u ordenes=%u dist_cm=%.0f spin_rc=%d duty=%u,%u,%u,%u uptime_s=%lu\n", actual, ordenes, dist_cm, (int)spin_rc,
           ledcRead(2), ledcRead(3), ledcRead(4), ledcRead(5), millis() / 1000);
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, txt, HTTPD_RESP_USE_STRLEN);
}

bool iniciar_camara() {
  if (esp_camera_init(&cam) != ESP_OK) return false;
  sensor_t *s = esp_camera_sensor_get();
  s->set_reg(s, 0x3008, 0xFF, 0x00);  // el driver deja el OV3660 en power-down: sin esto fb_get siempre es NULL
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
  if (cmd != 1) return VEL_GIRO;
  if (dist_cm >= DIST_LENTO_CM) return VEL_MAX;
  return VEL_MIN + (VEL_MAX - VEL_MIN) * (dist_cm - DIST_MIN_CM) / (DIST_LENTO_CM - DIST_MIN_CM);
}

void aplicar(uint8_t cmd) {
  if (cmd > 4) cmd = 0;  // código desconocido → ALTO
  if (cmd == 1 && obstaculo) cmd = 0;  // freno local: ATRÁS y giros sí se permiten para salir
  // IN en PWM y su pareja en 0: en la parte baja del ciclo el L298N frena el motor (IN1=IN2=0 con EN alto)
  uint32_t duty = 255 * velocidad(cmd) / 100;
  for (int i = 0; i < 4; i++) ledcWrite(PWM_CANAL0 + i, TABLA[cmd][i] ? duty : 0);
  if (cmd != actual) Serial.printf("%s (%d)\n", NOMBRES[cmd], cmd);
  actual = cmd;
}

void cmd_CBK(const void *msg_in) {
  ultima_orden = millis();
  ordenes++;
  aplicar(((const std_msgs__msg__UInt8 *)msg_in)->data);
}

void setup() {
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

  set_microros_wifi_transports(WIFI_SSID, WIFI_PASS, AGENT_IP, AGENT_PORT);
  WiFi.setSleep(false);  // con el hotspot del celular el ping baja de ~200 a ~80 ms
  Serial.printf("WiFi OK, IP %s. Esperando agente...\n", WiFi.localIP().toString().c_str());
  if (camara) iniciar_http();
  // OTA: pio run -e ota -t upload. Atiende también mientras busca el agente o tras un RCCHECK fallido
  ArduinoOTA.setHostname("carrito");
  ArduinoOTA.setPassword(OTA_PASS);
  ArduinoOTA.onStart([]() { aplicar(0); Serial.println("OTA: actualizando"); });  // handle() bloquea: motores quietos
  ArduinoOTA.begin();
  while (rmw_uros_ping_agent(1000, 1) != RMW_RET_OK) {
    ArduinoOTA.handle();
    digitalWrite(LED_PIN, !digitalRead(LED_PIN));
  }
  digitalWrite(LED_PIN, HIGH);

  allocator = rcl_get_default_allocator();
  RCCHECK(rclc_support_init(&support, 0, NULL, &allocator));
  RCCHECK(rclc_node_init_default(&node, "carrito_node", "", &support));
  RCCHECK(rclc_subscription_init_best_effort(&sub_cmd, &node,
      ROSIDL_GET_MSG_TYPE_SUPPORT(std_msgs, msg, UInt8), "car/command"));
  RCCHECK(rclc_publisher_init_best_effort(&pub_dist, &node,
      ROSIDL_GET_MSG_TYPE_SUPPORT(sensor_msgs, msg, Range), "car/distancia"));
  rango.header.frame_id.data = (char *)"ultrasonido";
  rango.header.frame_id.size = strlen(rango.header.frame_id.data);
  rango.header.frame_id.capacity = rango.header.frame_id.size + 1;
  rango.radiation_type = sensor_msgs__msg__Range__ULTRASOUND;
  rango.field_of_view = 0.26;
  rango.min_range = 0.02;
  rango.max_range = 1.03;  // tope de pulseIn(…, 6000)
  RCCHECK(rclc_executor_init(&executor, &support.context, 1, &allocator));
  RCCHECK(rclc_executor_add_subscription(&executor, &sub_cmd, &msg, &cmd_CBK, ON_NEW_DATA));
  Serial.println("Setup completo");
}

void loop() {
  ArduinoOTA.handle();
  spin_rc = rclc_executor_spin_some(&executor, RCL_MS_TO_NS(20));
  // Watchdog: el lado Linux debe republicar la orden (p. ej. 5 Hz) para seguir moviéndose
  if (actual != 0 && millis() - ultima_orden > TIMEOUT_MS) aplicar(0);
  if (millis() - ultima_medicion >= MEDIR_MS) {
    ultima_medicion = millis();
    float d = dist_cm = distancia_cm();
    if ((d < DIST_MIN_CM) != obstaculo) Serial.printf(d < DIST_MIN_CM ? "Obstaculo a %.0f cm\n" : "Camino libre\n", d);
    obstaculo = d < DIST_MIN_CM;
    if (actual == 1) aplicar(1);  // recalcula la rampa (o frena si ya hay obstáculo)
    rango.range = d >= 999 ? INFINITY : d / 100;  // REP 117: +inf = nada en rango
    rcl_publish(&pub_dist, &rango, NULL);
  }
}
