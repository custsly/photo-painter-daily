# Keep the card wiring with the driver that calls it. src/glue.c implements
# the FatFs disk interface, so the generic diskio.c example is excluded.
add_library(FatFs_SPI STATIC
    ../Config/hw_config.c
    ff14a/source/ff.c
    ff14a/source/ffsystem.c
    ff14a/source/ffunicode.c
    sd_driver/crc.c
    sd_driver/sd_card.c
    sd_driver/sd_spi.c
    sd_driver/spi.c
    src/f_util.c
    src/ff_stdio.c
    src/glue.c
    src/my_debug.c
    src/rtc.c
)
target_include_directories(FatFs_SPI PUBLIC ff14a/source include sd_driver)
target_link_libraries(FatFs_SPI PUBLIC Config hardware_dma)
