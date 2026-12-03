idf_component_register(SRCS "skywatch.c" "provision.c" INCLUDE_DIRS "."
    REQUIRES esp_driver_gpio esp_driver_uart esp_event esp_netif esp_wifi esp_timer json lwip mbedtls mqtt nvs_flash)
