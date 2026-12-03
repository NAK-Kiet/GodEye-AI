#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/time.h>

#include "cJSON.h"
#include "driver/gpio.h"
#include "esp_crt_bundle.h"
#include "esp_event.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_random.h"
#include "esp_rom_sys.h"
#include "esp_sntp.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "mqtt_client.h"
#include "mbedtls/platform_util.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "provision.h"
#include "sdkconfig.h"

#define SENSOR_TOPIC "factory.io/Kaine/esp32_ultrasonic"
#define DEVICE_TOPIC "factory.io/Kaine/skywatch/device/status"
#define RELAY_COMMAND "factory.io/Kaine/skywatch/relay/set"
#define RELAY_STATE "factory.io/Kaine/skywatch/relay/state"
#define BROKER "wss://iot-mqtt-broker.kh-drdc.com/"
#define ECHO_TIMEOUT_US 30000
#define RELAY_LEASE_US INT64_C(15000000)
#define COMMAND_MAX_AGE_MS 4000

typedef struct {
    char request[33];
    char session[17];
    int64_t issued_ms;
    bool on;
} command_t;

static const char *TAG = "skywatch";
static QueueHandle_t commands;
static QueueHandle_t readings;
static esp_mqtt_client_handle_t mqtt_client;
static atomic_bool wifi_online, mqtt_online, subscribed;
static atomic_uint mqtt_generation;
static atomic_int subscribe_packet;
static atomic_bool relay_on;
static portMUX_TYPE relay_lock = portMUX_INITIALIZER_UNLOCKED;
static int64_t relay_lease;
static unsigned relay_generation;
static char mqtt_password[128];
static bool relay_output(bool on);

static int64_t timestamp_ms(void)
{
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return tv.tv_sec >= 1704067200 ? (int64_t)tv.tv_sec * 1000 + tv.tv_usec / 1000 : 0;
}

static bool hexadecimal(const char *s, size_t length)
{
    return s && strlen(s) == length && strspn(s, "0123456789abcdef") == length;
}

static void read_command(const esp_mqtt_event_t *event)
{
    if (event->retain || event->current_data_offset != 0 ||
        event->data_len != event->total_data_len || event->data_len < 1 || event->data_len > 256 ||
        event->topic_len != (int)strlen(RELAY_COMMAND) ||
        memcmp(event->topic, RELAY_COMMAND, event->topic_len) != 0) {
        return;
    }
    char buffer[257];
    memcpy(buffer, event->data, event->data_len);
    buffer[event->data_len] = '\0';
    cJSON *json = cJSON_ParseWithOpts(buffer, NULL, true);
    const cJSON *request = cJSON_GetObjectItemCaseSensitive(json, "request_id");
    const cJSON *session = cJSON_GetObjectItemCaseSensitive(json, "boot_id");
    const cJSON *state = cJSON_GetObjectItemCaseSensitive(json, "state");
    const cJSON *issued = cJSON_GetObjectItemCaseSensitive(json, "issued_at_ms");
    if (cJSON_IsString(request) && hexadecimal(request->valuestring, 32) &&
        cJSON_IsString(session) && hexadecimal(session->valuestring, 16) &&
        cJSON_IsString(state) && cJSON_IsNumber(issued) &&
        issued->valuedouble > 0 && issued->valuedouble < 8640000000000000.0 &&
        (!strcmp(state->valuestring, "on") || !strcmp(state->valuestring, "off"))) {
        command_t command = {.issued_ms = (int64_t)issued->valuedouble,
                             .on = !strcmp(state->valuestring, "on")};
        memcpy(command.request, request->valuestring, sizeof(command.request));
        memcpy(command.session, session->valuestring, sizeof(command.session));
        xQueueOverwrite(commands, &command);
    }
    cJSON_Delete(json);
}

static void mqtt_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    esp_mqtt_event_handle_t event = data;
    switch (id) {
    case MQTT_EVENT_CONNECTED:
        atomic_store(&subscribed, false);
        atomic_fetch_add(&mqtt_generation, 1);
        atomic_store(&mqtt_online, true);
#ifdef CONFIG_SKYWATCH_RELAY_ARM
        atomic_store(&subscribe_packet, esp_mqtt_client_subscribe(event->client, RELAY_COMMAND, 0));
#endif
        ESP_LOGI(TAG, "Factory-AIoT MQTT authenticated");
        break;
    case MQTT_EVENT_SUBSCRIBED:
        if (event->msg_id == atomic_load(&subscribe_packet) && event->data &&
            event->data_len >= 1 && (unsigned char)event->data[0] != 0x80) {
            atomic_store(&subscribed, true);
        }
        break;
    case MQTT_EVENT_DISCONNECTED:
        if (atomic_exchange(&mqtt_online, false)) {
            ESP_LOGW(TAG, "Factory-AIoT MQTT disconnected");
        }
        atomic_store(&subscribed, false);
        break;
    case MQTT_EVENT_DATA:
        read_command(event);
        break;
    default:
        break;
    }
}

static void network_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        atomic_store(&wifi_online, true);
        ESP_LOGI(TAG, "Wi-Fi station received an address");
    } else if ((base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) ||
               (base == IP_EVENT && id == IP_EVENT_STA_LOST_IP)) {
        atomic_store(&wifi_online, false);
        atomic_store(&subscribed, false);
    }
}

static bool load_credentials(wifi_config_t *config)
{
    nvs_handle_t store;
    if (nvs_open("skywatch", NVS_READONLY, &store) != ESP_OK) {
        return false;
    }
    char ssid[33], wifi_password[64];
    size_t ssid_size = sizeof(ssid), wifi_size = sizeof(wifi_password);
    size_t mqtt_size = sizeof(mqtt_password);
    bool loaded = nvs_get_str(store, "wifi_ssid", ssid, &ssid_size) == ESP_OK &&
                  nvs_get_str(store, "wifi_password", wifi_password, &wifi_size) == ESP_OK &&
                  nvs_get_str(store, "mqtt_password", mqtt_password, &mqtt_size) == ESP_OK &&
                  ssid_size > 1 && wifi_size >= 9 && mqtt_size > 1;
    if (loaded) {
        memcpy(config->sta.ssid, ssid, ssid_size - 1);
        memcpy(config->sta.password, wifi_password, wifi_size - 1);
        config->sta.threshold.authmode = WIFI_AUTH_WPA2_PSK;
    }
    nvs_close(store);
    mbedtls_platform_zeroize(wifi_password, sizeof(wifi_password));
    return loaded;
}

static bool wait_for_level(gpio_num_t pin, int level, int64_t deadline)
{
    while (gpio_get_level(pin) != level) {
        if (esp_timer_get_time() >= deadline) {
            return false;
        }
    }
    return true;
}

static double measure_distance(gpio_num_t trigger, gpio_num_t echo)
{
    if (gpio_get_level(echo)) {
        return -1;
    }
    gpio_set_level(trigger, 1);
    esp_rom_delay_us(10);
    gpio_set_level(trigger, 0);
    int64_t deadline = esp_timer_get_time() + ECHO_TIMEOUT_US;
    if (!wait_for_level(echo, 1, deadline)) {
        return -1;
    }
    int64_t start = esp_timer_get_time();
    if (!wait_for_level(echo, 0, deadline)) {
        return -1;
    }
    return (esp_timer_get_time() - start) * 0.01715;
}

typedef struct {
    double cm;
    int64_t timestamp;
    const char *status;
} sensor_reading_t;

static void sample_sensor(void *unused)
{
    for (;;) {
        double cm = measure_distance(CONFIG_SKYWATCH_TRIGGER_GPIO, CONFIG_SKYWATCH_ECHO_GPIO);
        sensor_reading_t reading = {
            .cm = cm, .timestamp = timestamp_ms(),
            .status = cm < 0 ? "no_echo" : cm < 2 || cm > 400 ? "out_of_range" : "ok",
        };
        xQueueOverwrite(readings, &reading);
        if (strcmp(reading.status, "ok") == 0) {
            ESP_LOGI(TAG, "HC-SR04 distance_cm=%.1f sensor_status=ok", cm);
        } else {
            ESP_LOGI(TAG, "HC-SR04 distance_cm=null sensor_status=%s", reading.status);
        }
        vTaskDelay(pdMS_TO_TICKS(2000));
    }
}

static bool relay_output(bool on)
{
#ifdef CONFIG_SKYWATCH_RELAY_ACTIVE_HIGH
    const int active = 1;
#else
    const int active = 0;
#endif
    return gpio_set_level(CONFIG_SKYWATCH_RELAY_GPIO, on ? active : !active) == ESP_OK;
}

static void set_relay(bool on, unsigned generation)
{
    portENTER_CRITICAL(&relay_lock);
    if (!on || (atomic_load(&wifi_online) && atomic_load(&subscribed) &&
                generation == atomic_load(&mqtt_generation))) {
        if (relay_output(on)) {
            atomic_store(&relay_on, on);
            if (on) {
                relay_lease = esp_timer_get_time() + RELAY_LEASE_US;
                relay_generation = generation;
            }
        }
    }
    portEXIT_CRITICAL(&relay_lock);
}

static void relay_guard(void *unused)
{
    for (;;) {
        portENTER_CRITICAL(&relay_lock);
        if (atomic_load(&relay_on) &&
            (!atomic_load(&wifi_online) || !atomic_load(&subscribed) ||
             atomic_load(&mqtt_generation) != relay_generation || esp_timer_get_time() >= relay_lease) &&
            relay_output(false)) {
            atomic_store(&relay_on, false);
        }
        portEXIT_CRITICAL(&relay_lock);
        vTaskDelay(pdMS_TO_TICKS(40));
    }
}

static void publish_state(const char *session, bool on, const char *request)
{
    char payload[180];
    snprintf(payload, sizeof(payload),
             "{\"boot_id\":\"%s\",\"state\":\"%s\",\"request_id\":\"%s\"}",
             session, on ? "on" : "off", request);
    esp_mqtt_client_publish(mqtt_client, RELAY_STATE, payload, 0, 0, 0);
}

void app_main(void)
{
    const gpio_num_t trigger = CONFIG_SKYWATCH_TRIGGER_GPIO;
    const gpio_num_t echo = CONFIG_SKYWATCH_ECHO_GPIO;
    bool sensor_ready = GPIO_IS_VALID_OUTPUT_GPIO(trigger) && GPIO_IS_VALID_GPIO(echo) &&
                        trigger != echo;
    bool relay_ready = false;
#ifdef CONFIG_SKYWATCH_RELAY_ARM
    const gpio_num_t relay = CONFIG_SKYWATCH_RELAY_GPIO;
    if (GPIO_IS_VALID_OUTPUT_GPIO(relay) && relay != trigger && relay != echo) {
        relay_ready = relay_output(false) && gpio_set_direction(relay, GPIO_MODE_OUTPUT) == ESP_OK
                      && relay_output(false);
    }
#endif
    if (sensor_ready) {
        gpio_set_level(trigger, 0);
        sensor_ready = gpio_set_direction(trigger, GPIO_MODE_OUTPUT) == ESP_OK &&
                       gpio_set_direction(echo, GPIO_MODE_INPUT) == ESP_OK &&
                       gpio_set_pull_mode(echo, GPIO_PULLDOWN_ONLY) == ESP_OK;
    }
    if (sensor_ready) {
        readings = xQueueCreate(1, sizeof(sensor_reading_t));
        if (!readings || xTaskCreate(sample_sensor, "ultrasonic", 4096, NULL, 4, NULL) != pdPASS) {
            if (readings) {
                vQueueDelete(readings);
                readings = NULL;
            }
            ESP_LOGE(TAG, "Ultrasonic sampling task unavailable");
        }
    }
    if (nvs_flash_init() != ESP_OK) {
        ESP_LOGE(TAG, "NVS initialization failed");
        return;
    }
    wifi_config_t config = {0};
    if (!load_credentials(&config)) {
        ESP_LOGW(TAG, "Wi-Fi or MQTT provisioning missing");
        wait_for_usb_provisioning();
        return;
    }
    commands = xQueueCreate(1, sizeof(command_t));
    if (!commands) {
        ESP_LOGE(TAG, "Command queue unavailable");
        return;
    }
    if (relay_ready && xTaskCreate(relay_guard, "relay_guard", 2048, NULL, 8, NULL) != pdPASS) {
        relay_ready = false;
    }
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();
    wifi_init_config_t wifi = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&wifi));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, network_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, network_event, NULL));
    ESP_ERROR_CHECK(esp_event_handler_register(IP_EVENT, IP_EVENT_STA_LOST_IP, network_event, NULL));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &config));
    mbedtls_platform_zeroize(&config, sizeof(config));
    ESP_ERROR_CHECK(esp_wifi_start());
    esp_sntp_setoperatingmode(SNTP_OPMODE_POLL);
    esp_sntp_setservername(0, "pool.ntp.org");
    esp_sntp_init();
    esp_mqtt_client_config_t broker = {
        .broker.address.uri = BROKER,
        .broker.verification.crt_bundle_attach = esp_crt_bundle_attach,
        .credentials.username = "Kaine",
        .credentials.authentication.password = mqtt_password,
        .network.reconnect_timeout_ms = 3000,
        .network.timeout_ms = 1000,
    };
    mqtt_client = esp_mqtt_client_init(&broker);
    if (!mqtt_client) {
        ESP_LOGE(TAG, "MQTT client initialization failed");
        return;
    }
    ESP_ERROR_CHECK(esp_mqtt_client_register_event(mqtt_client, ESP_EVENT_ANY_ID, mqtt_event, NULL));
    ESP_ERROR_CHECK(esp_mqtt_client_start(mqtt_client));

    char session[17] = "";
    unsigned generation = 0;
    int64_t next_wifi = 0, next_sample = 0, last_on = 0;
    for (;;) {
        int64_t now = esp_timer_get_time();
        bool wifi_ok = atomic_load(&wifi_online);
        bool online = wifi_ok && atomic_load(&mqtt_online);
        unsigned current_generation = atomic_load(&mqtt_generation);
        if (!wifi_ok && now >= next_wifi) {
            esp_wifi_connect();
            next_wifi = now + 5000000;
        }
        if (!online) {
            xQueueReset(commands);
        } else {
            if (generation != current_generation) {
                generation = current_generation;
                snprintf(session, sizeof(session), "%08lx%08lx",
                         (unsigned long)esp_random(), (unsigned long)esp_random());
                last_on = 0;
                next_sample = 0;
            }
            command_t command;
            int64_t wall = timestamp_ms();
            if (xQueueReceive(commands, &command, 0) && atomic_load(&subscribed) &&
                strcmp(command.session, session) == 0) {
                if (!command.on && relay_ready) {
                    set_relay(false, generation);
                    if (command.issued_ms > last_on) {
                        last_on = command.issued_ms;
                    }
                } else if (command.on && relay_ready && wall &&
                           command.issued_ms > last_on && command.issued_ms <= wall + 1000 &&
                           wall - command.issued_ms <= COMMAND_MAX_AGE_MS) {
                    last_on = command.issued_ms;
                    set_relay(true, generation);
                }
                publish_state(session, atomic_load(&relay_on), command.request);
            }
            if (now >= next_sample) {
                char payload[256], distance[32] = "null", time_field[32] = "null";
                if (wall) {
                    snprintf(time_field, sizeof(time_field), "%lld", (long long)wall);
                }
                sensor_reading_t reading;
                if (readings && xQueuePeek(readings, &reading, 0) == pdTRUE) {
                    char measured_at[32] = "null";
                    if (reading.timestamp) {
                        snprintf(measured_at, sizeof(measured_at), "%lld", (long long)reading.timestamp);
                    }
                    if (strcmp(reading.status, "ok") == 0) {
                        snprintf(distance, sizeof(distance), "%.1f", reading.cm);
                    }
                    snprintf(payload, sizeof(payload),
                             "{\"distance_cm\":%s,\"timestamp_ms\":%s,"
                             "\"sensor_status\":\"%s\",\"connectivity_status\":\"online\"}",
                             distance, measured_at, reading.status);
                    esp_mqtt_client_publish(mqtt_client, SENSOR_TOPIC, payload, 0, 0, 0);
                }
                snprintf(payload, sizeof(payload),
                         "{\"boot_id\":\"%s\",\"connectivity_status\":\"online\","
                         "\"relay_ready\":%s,\"timestamp_ms\":%s}",
                         session, relay_ready && wall && atomic_load(&subscribed) ? "true" : "false",
                         time_field);
                esp_mqtt_client_publish(mqtt_client, DEVICE_TOPIC, payload, 0, 0, 0);
                publish_state(session, atomic_load(&relay_on), "");
                next_sample = now + 2000000;
            }
        }
        vTaskDelay(pdMS_TO_TICKS(40));
    }
}
