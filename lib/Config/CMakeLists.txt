add_library(Config STATIC DEV_Config.c)
target_include_directories(Config PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(Config PUBLIC pico_stdlib hardware_i2c hardware_adc hardware_spi)
