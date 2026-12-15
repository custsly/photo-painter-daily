#ifndef PHOTO_STATE_STORE_H
#define PHOTO_STATE_STORE_H
#include "daily.h"
#define STORE_BYTES 16384u
#define STORE_BANK 8192u
#define STORE_RECORD 512u
/* Offsets passed to this interface are relative to the reserved 16 KiB area. */
typedef struct {
    bool (*read)(uint32_t offset, void *data, size_t size);
    bool (*program)(uint32_t offset, const void *data, size_t size);
    bool (*erase)(uint32_t offset, size_t size);
} store_io_t;
typedef struct { store_io_t io; uint64_t sequence; int latest; } state_store_t;
bool state_store_load(state_store_t *store, store_io_t io, daily_state_t *state);
bool state_store_save(state_store_t *store, const daily_state_t *state);
#endif
