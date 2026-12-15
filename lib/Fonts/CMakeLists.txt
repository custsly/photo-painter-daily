add_library(Fonts STATIC
    font8.c font12.c font16.c font20.c font24.c
    font12CN.c font24CN.c
)
target_include_directories(Fonts PUBLIC "${CMAKE_CURRENT_SOURCE_DIR}")
