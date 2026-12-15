add_library(examples STATIC photo_service.c ImageData.c EPD_7in3e_test.c)
target_include_directories(examples PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(examples PRIVATE GUI ePaper FatFs_SPI Config)
