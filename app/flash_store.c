#include "flash_store.h"
#include "hardware/flash.h"
#include "hardware/watchdog.h"
#include "pico/flash.h"
#include "pico/platform.h"
#include <string.h>

#define STORE_OFFSET (4u * 1024u * 1024u - STORE_BYTES)
typedef struct { uint32_t offset; const uint8_t *data; size_t size; bool erase; } operation_t;
static void __not_in_flash_func(execute)(void *arg) {
    operation_t *op = arg;
    if (op->erase) flash_range_erase(STORE_OFFSET + op->offset, op->size);
    else flash_range_program(STORE_OFFSET + op->offset, op->data, op->size);
}
static bool read_store(uint32_t offset, void *data, size_t size) {
    if (offset > STORE_BYTES || size > STORE_BYTES-offset) return false;
    memcpy(data, (const void *)(XIP_BASE + STORE_OFFSET + offset), size);
    return true;
}
static bool program_store(uint32_t offset, const void *data, size_t size) {
    if (offset%FLASH_PAGE_SIZE || size%FLASH_PAGE_SIZE || offset>STORE_BYTES || size>STORE_BYTES-offset) return false;
    operation_t op = {offset,data,size,false};
    watchdog_update();
    return flash_safe_execute(execute,&op,1000) == PICO_OK;
}
static bool erase_store(uint32_t offset, size_t size) {
    if (offset%FLASH_SECTOR_SIZE || size%FLASH_SECTOR_SIZE || offset>STORE_BYTES || size>STORE_BYTES-offset) return false;
    operation_t op = {offset,NULL,size,true};
    watchdog_update();
    return flash_safe_execute(execute,&op,1000) == PICO_OK;
}
store_io_t flash_store_io(void) {
    return (store_io_t){read_store,program_store,erase_store};
}
