#include <stdint.h>
#include <stdlib.h>
extern _Bool is_empty_slot(void);
static int64_t drops;
void on_ref_drop(int64_t h) {
    if (h != 42 || !is_empty_slot()) abort();
    drops++;
}
int64_t ref_drops(void) { return drops; }
