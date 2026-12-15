add_library(ePaper STATIC EPD_7in3e.c)
target_include_directories(ePaper PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
target_link_libraries(ePaper PUBLIC Config)
