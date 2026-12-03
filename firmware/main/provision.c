#include <stdbool.h>
#include <stdio.h>
#include <string.h>

#include "cJSON.h"
#include "driver/uart.h"
#include "esp_log.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "mbedtls/platform_util.h"
#include "nvs.h"
#include "provision.h"

#define PREFIX "SKYWATCH_PROVISION "

static bool valid_string(const cJSON *item, size_t minimum, size_t maximum)
{
    if (!cJSON_IsString(item)) {
        return false;
    }
    size_t length = strlen(item->valuestring);
    return length >= minimum && length <= maximum;
}

static bool save_credentials(char *line)
{
    if (strncmp(line, PREFIX, sizeof(PREFIX) - 1) != 0) {
        return false;
    }
    cJSON *json = cJSON_ParseWithOpts(line + sizeof(PREFIX) - 1, NULL, true);
    cJSON *ssid = cJSON_GetObjectItemCaseSensitive(json, "wifi_ssid");
    cJSON *wifi = cJSON_GetObjectItemCaseSensitive(json, "wifi_password");
    cJSON *mqtt = cJSON_GetObjectItemCaseSensitive(json, "mqtt_password");
    bool saved = false;
    if (valid_string(ssid, 1, 32) && valid_string(wifi, 8, 63) &&
        valid_string(mqtt, 1, 127)) {
        nvs_handle_t store;
        if (nvs_open("skywatch", NVS_READWRITE, &store) == ESP_OK) {
            saved = nvs_set_str(store, "wifi_ssid", ssid->valuestring) == ESP_OK &&
                    nvs_set_str(store, "wifi_password", wifi->valuestring) == ESP_OK &&
                    nvs_set_str(store, "mqtt_password", mqtt->valuestring) == ESP_OK &&
                    nvs_commit(store) == ESP_OK;
            nvs_close(store);
        }
    }
    if (cJSON_IsString(wifi)) {
        mbedtls_platform_zeroize(wifi->valuestring, strlen(wifi->valuestring));
    }
    if (cJSON_IsString(mqtt)) {
        mbedtls_platform_zeroize(mqtt->valuestring, strlen(mqtt->valuestring));
    }
    cJSON_Delete(json);
    return saved;
}

void wait_for_usb_provisioning(void)
{
    if (uart_driver_install(UART_NUM_0, 2048, 0, 0, NULL, 0) != ESP_OK) {
        ESP_LOGE("skywatch", "USB provisioning UART unavailable");
        return;
    }
    puts("SKYWATCH_USB_PROVISIONING_READY");
    static char line[1536];
    size_t length = 0;
    bool overflow = false;
    for (;;) {
        unsigned char byte;
        if (uart_read_bytes(UART_NUM_0, &byte, 1, pdMS_TO_TICKS(100)) != 1) {
            continue;
        }
        if (byte == '\n') {
            line[length] = '\0';
            bool status = !overflow && strcmp(line, "SKYWATCH_STATUS") == 0;
            bool request = !overflow && strncmp(line, PREFIX, sizeof(PREFIX) - 1) == 0;
            bool saved = request && save_credentials(line);
            mbedtls_platform_zeroize(line, sizeof(line));
            length = 0;
            overflow = false;
            if (status) {
                puts("SKYWATCH_USB_PROVISIONING_READY");
                fflush(stdout);
            }
            if (saved) {
                puts("SKYWATCH_PROVISIONED");
                fflush(stdout);
                vTaskDelay(pdMS_TO_TICKS(250));
                esp_restart();
            }
            if (request) {
                puts("SKYWATCH_PROVISION_FAILED");
                fflush(stdout);
            }
        } else if (byte != '\r') {
            if (length < sizeof(line) - 1 && byte != '\0') {
                line[length++] = byte;
            } else {
                overflow = true;
            }
        }
    }
}
