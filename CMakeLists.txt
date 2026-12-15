cmake_minimum_required(VERSION 3.13)

# The Pico VS Code extension reads these settings before SDK import.
set(sdkVersion 2.0.0)
set(toolchainVersion 13_2_Rel1)
set(picotoolVersion 2.0.0)
if(CMAKE_HOST_WIN32)
    set(USERHOME "$ENV{USERPROFILE}")
else()
    set(USERHOME "$ENV{HOME}")
endif()
set(picoVscode "${USERHOME}/.pico-sdk/cmake/pico-vscode.cmake")
include("${picoVscode}" OPTIONAL)

set(PICO_BOARD pico2 CACHE STRING "Pico SDK board for the RP2350 firmware")
include(pico_sdk_import.cmake)
project(PhotoPainterDaily LANGUAGES C CXX ASM)
pico_sdk_init()

add_subdirectory(lib/Config)
add_subdirectory(lib/FatFs_SPI)
add_subdirectory(lib/Fonts)
add_subdirectory(lib/GUI)
add_subdirectory(lib/e-Paper)
add_subdirectory(lib/RTC)
add_subdirectory(examples)

set(daily_sources main.c app/daily.c app/state_store.c app/flash_store.c)
add_executable(epd ${daily_sources})
set_source_files_properties(${daily_sources} PROPERTIES COMPILE_OPTIONS "-Wall;-Wextra;-Werror")
target_include_directories(epd PRIVATE app)
target_link_libraries(epd PRIVATE examples RTC FatFs_SPI Config hardware_flash pico_flash)
target_compile_definitions(epd PRIVATE
    PICO_STACK_SIZE=16384
    PICO_STDIO_USB_CONNECT_WAIT_TIMEOUT_MS=0
    PICO_STDIO_USB_STDOUT_TIMEOUT_US=10000
)
pico_enable_stdio_usb(epd 1)
pico_enable_stdio_uart(epd 0)

# Start with the pinned RP2350 map. Reserve the final 16 KiB of main SRAM
# for the core 0 stack and keep the heap below it.
set(sdk_map "${PICO_SDK_PATH}/src/rp2_common/pico_crt0/rp2350/memmap_default.ld")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS "${sdk_map}")
file(READ "${sdk_map}" DAILY_LINKER)
string(REPLACE "INCLUDE \"pico_flash_region.ld\""
    "FLASH(rx) : ORIGIN = 0x10000000, LENGTH = 0x3fb000" DAILY_LINKER "${DAILY_LINKER}")
string(REPLACE "RAM(rwx) : ORIGIN =  0x20000000, LENGTH = 512k"
    "RAM(rwx) : ORIGIN =  0x20000000, LENGTH = 496k" DAILY_LINKER "${DAILY_LINKER}")
string(REPLACE "SCRATCH_Y(rwx) : ORIGIN = 0x20081000, LENGTH = 4k"
    "SCRATCH_Y(rwx) : ORIGIN = 0x2007c000, LENGTH = 16k" DAILY_LINKER "${DAILY_LINKER}")
if(NOT DAILY_LINKER MATCHES "LENGTH = 0x3fb000" OR NOT DAILY_LINKER MATCHES "LENGTH = 496k"
   OR NOT DAILY_LINKER MATCHES "ORIGIN = 0x2007c000, LENGTH = 16k")
    message(FATAL_ERROR "Unsupported SDK linker layout; check journal/stack reservations")
endif()
set(daily_map "${CMAKE_CURRENT_BINARY_DIR}/daily_memmap.ld")
file(WRITE "${daily_map}" "${DAILY_LINKER}")
pico_set_linker_script(epd "${daily_map}")

# Keep the E9 block in the erase sector immediately before the journal at 0x103fc000.
set_property(TARGET epd PROPERTY PICOTOOL_EXTRA_UF2_ARGS "--abs-block" "0x103fbf00")
pico_add_extra_outputs(epd)
