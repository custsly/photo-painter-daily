add_library(RTC STATIC waveshare_PCF85063.c)
target_include_directories(RTC PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(RTC PRIVATE Config)
