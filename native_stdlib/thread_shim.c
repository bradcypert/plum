// Threads and channels for the SELF-HOSTED backend.
//
// The real backend emits its own pthread calls and a channel queue
// directly as LLVM IR (`plum_codegen::emit_channel_runtime`). The
// self-hosted backend reaches the same primitives through this shim
// instead, for the same reason it reaches directories and processes
// through `dir_shim.c`/`process_shim.c`: writing a mutex/condvar queue
// by hand in LLVM IR is a great deal of fiddly text to get right, and
// none of it is Plum-specific.
//
// Handles are opaque `long long`s rather than pointers so the Plum side
// can hold them in an ordinary `Int`-shaped slot with no lifetime of
// its own. The values happen to BE pointers; nothing on the Plum side
// may assume that.
//
// Values crossing a channel are `void *`. What they point at is the
// caller's business -- the self-hosted backend boxes each sent value
// into one malloc'd word, because a channel is typed on the Plum side
// and the box's contents are therefore always the same shape for a
// given channel.

#include <errno.h>
#include <pthread.h>
#include <time.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

// Ref cells keep their two-word layout. All aliases use the same stripe.
// Stripes live for the process lifetime, including detached task cleanup.
// Only the payload transfer and a non-allocating retain run under a lock.
enum { PLUM_REF_STRIPES = 256 };
static pthread_mutex_t ref_stripes[PLUM_REF_STRIPES];
static pthread_once_t ref_once = PTHREAD_ONCE_INIT;

static void init_ref_stripes(void) {
    for (size_t i = 0; i < PLUM_REF_STRIPES; ++i) {
        if (pthread_mutex_init(&ref_stripes[i], NULL) != 0) abort();
    }
}

static pthread_mutex_t *ref_stripe(const void *cell) {
    uintptr_t key = (uintptr_t)cell >> 3;
    key ^= key >> 8;
    key ^= key >> 16;
    return &ref_stripes[key % PLUM_REF_STRIPES];
}

void plum_ref_lock(const void *cell) {
    if (pthread_once(&ref_once, init_ref_stripes) != 0) abort();
    if (pthread_mutex_lock(ref_stripe(cell)) != 0) abort();
}

void plum_ref_unlock(const void *cell) {
    if (pthread_mutex_unlock(ref_stripe(cell)) != 0) abort();
}

// --- Threads ---

// `refs` is 2 at birth: one for the running thread, one for the Plum
// `Task` cell. Whichever lets go LAST frees the struct, which is what
// makes "the task outlives the handle" and "the handle outlives the
// task" both work without either side knowing which happened.
//
// `joined` says `.join()` has already taken the result. It is what
// turns a second join from undefined behaviour into a clean abort, now
// that a refcounted `Task` cell can be copied and joined twice.
typedef struct {
    void (*fn)(void *, void *);
    void *arg;
    void *result;
    void (*result_release)(void *);
    pthread_t id;
    pthread_mutex_t lock;
    int refs;
    int joined;
    int detached;
} plum_task;

// Drops one reference and frees at zero. The caller must NOT hold
// `t->lock`.
static void plum_task_unref(plum_task *t) {
    pthread_mutex_lock(&t->lock);
    t->refs--;
    int dead = (t->refs == 0);
    pthread_mutex_unlock(&t->lock);
    if (!dead) return;
    // Nobody joined, so the boxed result is nobody's -- release what it
    // holds and free the box, or it leaks exactly the way the whole
    // change is meant to stop.
    if (t->result && !t->joined) {
        if (t->result_release) t->result_release(*(void **)t->result);
        free(t->result);
    }
    pthread_mutex_destroy(&t->lock);
    free(t);
}

static void *plum_task_trampoline(void *raw) {
    plum_task *t = (plum_task *)raw;
    t->fn(t->arg, t->result);
    // The callback was installed before pthread_create, so either final
    // owner can release an unjoined result, including a detached worker.
    plum_task_unref(t);
    return NULL;
}

// On failure, the caller still owns arg. On success, the worker owns it.
// Allocate the result box BEFORE starting the worker: no allocation can
// fail between running the body and storing its returned owned value.
long long thread_spawn(void (*fn)(void *, void *), void *arg,
                       void (*result_release)(void *)) {
    plum_task *t = (plum_task *)malloc(sizeof(plum_task));
    if (!t) return 0;
    t->result = malloc(8);
    if (!t->result) {
        free(t);
        return 0;
    }
    t->fn = fn;
    t->arg = arg;
    t->result_release = result_release;
    if (pthread_mutex_init(&t->lock, NULL) != 0) {
        free(t->result);
        free(t);
        return 0;
    }
    t->refs = 2;
    t->joined = 0;
    t->detached = 0;
    if (pthread_create(&t->id, NULL, plum_task_trampoline, t) != 0) {
        pthread_mutex_destroy(&t->lock);
        free(t->result);
        free(t);
        return 0;
    }
    return (long long)(intptr_t)t;
}

// Fixed diagnostics need no allocation, including under memory pressure.
// Generated code releases untransferred inputs before calling this.
void thread_fail(long long operation) {
    const char *message = operation == 0 ? "panic: task creation failed\n" :
                          operation == 1 ? "panic: channel creation failed\n" :
                                           "panic: channel send failed\n";
    fputs(message, stdout);
    exit(1);
}

// A second join is an ERROR, not undefined. It used to be prevented by
// `.join()` consuming the task; a refcounted `Task` cell can be copied,
// so the guarantee moved here where it can actually be enforced.
//
// The struct is NOT freed here -- the Plum cell still holds a
// reference, and `task_release` frees it when that goes.
void *thread_join(long long handle) {
    plum_task *t = (plum_task *)(intptr_t)handle;
    if (!t) return NULL;
    pthread_mutex_lock(&t->lock);
    if (t->joined) {
        pthread_mutex_unlock(&t->lock);
        // Same shape as the runtime's own `@plum_bounds_fail`: say
        // what happened on stdout and stop. There is no error channel
        // back into Plum from a shim.
        printf("panic: task already joined\n");
        exit(1);
        return NULL;
    }
    t->joined = 1;
    pthread_mutex_unlock(&t->lock);
    pthread_join(t->id, NULL);
    return t->result;
}

// The Plum `Task` cell's last reference is gone.
//
// If nobody joined, the thread is DETACHED rather than waited for: a
// scope exit that blocked for an unbounded time with nothing at the
// call site saying so would be worse than the leak this replaces. The
// body keeps running and its result is dropped.
void task_release(long long handle) {
    plum_task *t = (plum_task *)(intptr_t)handle;
    if (!t) return;
    pthread_mutex_lock(&t->lock);
    int detach = (!t->joined && !t->detached);
    if (detach) t->detached = 1;
    pthread_mutex_unlock(&t->lock);
    if (detach) pthread_detach(t->id);
    plum_task_unref(t);
}

// --- Channels ---
//
// An unbounded queue with a mutex and a condition variable. Unbounded
// because a bounded one needs a second condvar and a policy for what a
// full channel does to a sender, and neither compiler's surface syntax
// exposes a capacity to choose one with.

typedef struct plum_chan_node {
    void *value;
    struct plum_chan_node *next;
} plum_chan_node;

// Counts track wrapper cells, not aliases of a cell. Spawned copies retain
// their own endpoint kind. Zero senders means EOF after draining; zero
// receivers means queued values can never be delivered.
typedef struct {
    pthread_mutex_t lock;
    pthread_cond_t ready;
    plum_chan_node *head;
    plum_chan_node *tail;
    int senders;
    int receivers;
} plum_chan;

static pthread_mutex_t plum_sel_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t plum_sel_ready;
static int plum_sel_initialized;
static int plum_sel_monotonic;

// Called with sel_lock held, before any selector can wait. Sends before
// the first select need no broadcast: readiness lives in the channel queue.
static void plum_sel_init(void) {
    if (plum_sel_initialized) return;
    int status;
#if defined(__linux__) || defined(_WIN32)
    pthread_condattr_t attr;
    if (pthread_condattr_init(&attr) == 0) {
        if (pthread_condattr_setclock(&attr, CLOCK_MONOTONIC) == 0) {
            status = pthread_cond_init(&plum_sel_ready, &attr);
            if (status == 0) plum_sel_monotonic = 1;
        }
        pthread_condattr_destroy(&attr);
    }
#endif
    // Platforms without clock selection (including macOS), or a runtime
    // rejecting it, use the default condvar only for untimed selects.
    if (!plum_sel_monotonic) {
        status = pthread_cond_init(&plum_sel_ready, NULL);
        if (status != 0) {
            fputs("panic: channel select initialization failed\n", stdout);
            exit(1);
        }
    }
    plum_sel_initialized = 1;
}

// Return with sel_lock held. Never pass a realtime deadline to a timed
// wait: even a short realtime wait can hang after a backward clock step.
static int plum_sel_wait_until(const struct timespec *deadline) {
    if (plum_sel_monotonic)
        return pthread_cond_timedwait(&plum_sel_ready, &plum_sel_lock, deadline);
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    if (now.tv_sec > deadline->tv_sec ||
        (now.tv_sec == deadline->tv_sec && now.tv_nsec >= deadline->tv_nsec))
        return ETIMEDOUT;
    // Poll only on the portability fallback, in slices of at most 1ms.
    // Relative sleep is independent of wall time. Recheck the original
    // deadline after interruptions; never restart the timeout budget.
    struct timespec delay = {0, 1000000L};
    if (deadline->tv_sec == now.tv_sec &&
        deadline->tv_nsec - now.tv_nsec < delay.tv_nsec)
        delay.tv_nsec = deadline->tv_nsec - now.tv_nsec;
    else if (deadline->tv_sec == now.tv_sec + 1 &&
             1000000000L - now.tv_nsec + deadline->tv_nsec < delay.tv_nsec)
        delay.tv_nsec = 1000000000L - now.tv_nsec + deadline->tv_nsec;
    pthread_mutex_unlock(&plum_sel_lock);
    nanosleep(&delay, NULL);
    pthread_mutex_lock(&plum_sel_lock);
    return 0;
}

long long channel_new(void) {
    plum_chan *c = (plum_chan *)malloc(sizeof(plum_chan));
    if (!c) return 0;
    if (pthread_mutex_init(&c->lock, NULL) != 0) {
        free(c);
        return 0;
    }
    if (pthread_cond_init(&c->ready, NULL) != 0) {
        pthread_mutex_destroy(&c->lock);
        free(c);
        return 0;
    }
    c->head = NULL;
    c->tail = NULL;
    c->senders = 1;
    c->receivers = 1;
    return (long long)(intptr_t)c;
}

// A channel end's Plum wrapper cell is copied into each spawned closure,
// but every copy still points at this one queue. Retain the queue under
// its mutex so the per-thread wrapper cells can be released independently.
void channel_retain(long long handle, long long receiver) {
    plum_chan *c = (plum_chan *)(intptr_t)handle;
    if (!c) return;
    pthread_mutex_lock(&c->lock);
    if (receiver) c->receivers++; else c->senders++;
    pthread_mutex_unlock(&c->lock);
}

// 1 transfers value into the queue; -1 is disconnected; 0 is allocation
// failure. Both failures leave ownership with the caller.
long long channel_send(long long handle, void *value) {
    plum_chan *c = (plum_chan *)(intptr_t)handle;
    if (!c) return 0;
    plum_chan_node *n = (plum_chan_node *)malloc(sizeof(plum_chan_node));
    if (!n) return 0;
    n->value = value;
    n->next = NULL;
    pthread_mutex_lock(&c->lock);
    if (!c->receivers) {
        pthread_mutex_unlock(&c->lock);
        free(n);
        return -1; // Disconnected: caller still owns the payload.
    }
    if (c->tail) c->tail->next = n; else c->head = n;
    c->tail = n;
    // Signalled while the lock is HELD: a receiver woken before the
    // queue pointers were published would find an empty queue and, with
    // the predicate loop below, simply wait again -- correct but
    // wasteful. Holding it also keeps the wakeup ordered with the
    // enqueue for anyone reasoning about this later.
    pthread_cond_signal(&c->ready);
    pthread_mutex_unlock(&c->lock);
    // Woken AFTER this channel's lock is dropped, which is what keeps
    // the lock order one-way -- see `plum_sel_lock`. Broadcast rather
    // than signal because the waiters are selecting on different sets
    // of channels, so there is no such thing as "the right one" to
    // wake; each rechecks its own arms.
    pthread_mutex_lock(&plum_sel_lock);
    if (plum_sel_initialized) pthread_cond_broadcast(&plum_sel_ready);
    pthread_mutex_unlock(&plum_sel_lock);
    return 1;
}

// --- Selecting over several channels ---
//
// A channel's own condvar cannot express "wait until ANY of these has
// something", so there is one process-wide condvar that every send
// broadcasts on, and a `select` that finds nothing sleeps on it.
//
// The cost is one uncontended mutex per send, paid even by programs
// that never select. The alternative that avoids it -- registering a
// waiter on each channel -- is the only version with cross-channel lock
// ordering to get wrong, and this queue is unbounded and mutex-based
// already; it is not the place to spend that risk.
//
// LOCK ORDER is `sel_lock` then a channel's `lock`, and only ever that
// way round. `channel_select` holds `sel_lock` across its sweep, and
// the sweep takes each channel lock in turn. `channel_send` takes its
// channel lock and RELEASES it before taking `sel_lock`, so it never
// holds both in the other order and there is no cycle.
// Non-blocking readiness probe: a queued box or drained EOF is ready.
// A ready NULL box means EOF; an actual message always has a nonnull box.
static int plum_chan_try_recv(long long handle, void **out) {
    plum_chan *c = (plum_chan *)(intptr_t)handle;
    if (!c) { *out = NULL; return 1; }
    pthread_mutex_lock(&c->lock);
    plum_chan_node *n = c->head;
    if (n) {
        c->head = n->next;
        if (!c->head) c->tail = NULL;
    }
    int ready = n || !c->senders;
    pthread_mutex_unlock(&c->lock);
    *out = n ? n->value : NULL;
    free(n);
    return ready;
}

// Blocks until one of `handles` has a value or reaches EOF. Returns the
// winning INDEX and stores its box (NULL for EOF) through `out`.
//
// The whole loop is here rather than in generated code because every
// payload crosses as a `void *` box, so C can do all of it, and because
// the sweep has to happen with `sel_lock` HELD. That is what closes the
// missed-wakeup window: a send that arrives after the sweep looked at
// its channel cannot broadcast until this thread is already waiting.
//
// Arms are swept in index order, so an earlier arm wins a tie. That is
// a real fairness choice -- a hot arm 0 can starve arm 1 -- and it is
// the same order the retired backend used.
long long channel_select(const long long *handles, long long n, void **out) {
    *out = NULL;
    if (n <= 0) return -1;
    pthread_mutex_lock(&plum_sel_lock);
    plum_sel_init();
    for (;;) {
        for (long long i = 0; i < n; i++) {
            void *v;
            if (plum_chan_try_recv(handles[i], &v)) {
                pthread_mutex_unlock(&plum_sel_lock);
                *out = v;
                return i;
            }
        }
        pthread_cond_wait(&plum_sel_ready, &plum_sel_lock);
    }
}

// `channel_select`, bounded by a deadline. Returns the winning index,
// or -1 if `nanos` elapsed with nothing ready.
//
// A `nanos` of zero is a SWEEP AND GIVE UP, which is what `select`'s
// `else` arm compiles to: the deadline is already past, so the wait
// below returns `ETIMEDOUT` at once and nothing blocks. One code path
// serves "take one if ready, otherwise continue" and "wait this long",
// and the difference between them is a number.
//
// The deadline is computed ONCE, before the loop, and re-waited against
// on every wakeup. Computing a fresh `nanos`-from-now inside the loop
// would restart the clock on each spurious wakeup or each send on an
// unrelated channel, so a select could wait far longer than it was
// asked to and, under a busy enough process, never return.
//
// Both the deadline and the blocking primitive measure elapsed monotonic
// time. The fallback bounds each relative sleep instead of relying on a
// realtime condition-variable deadline.
long long channel_select_timeout(const long long *handles, long long n, void **out, long long nanos) {
    struct timespec deadline;
    *out = NULL;
    if (n <= 0) return -1;
    if (nanos < 0) nanos = 0;
    clock_gettime(CLOCK_MONOTONIC, &deadline);
    deadline.tv_sec += (time_t)(nanos / 1000000000LL);
    deadline.tv_nsec += (long)(nanos % 1000000000LL);
    if (deadline.tv_nsec >= 1000000000L) {
        deadline.tv_sec += 1;
        deadline.tv_nsec -= 1000000000L;
    }
    pthread_mutex_lock(&plum_sel_lock);
    plum_sel_init();
    for (;;) {
        for (long long i = 0; i < n; i++) {
            void *v;
            if (plum_chan_try_recv(handles[i], &v)) {
                pthread_mutex_unlock(&plum_sel_lock);
                *out = v;
                return i;
            }
        }
        // A sweep happens BEFORE the first wait and after every wakeup,
        // so a value that arrived before this call is still seen even
        // when the deadline has already passed.
        if (plum_sel_wait_until(&deadline) == ETIMEDOUT) {
            // One last sweep: a send may have landed between the last
            // one and the deadline expiring, and reporting a timeout
            // while a value sits in the queue would lose it.
            for (long long i = 0; i < n; i++) {
                void *v;
                if (plum_chan_try_recv(handles[i], &v)) {
                    pthread_mutex_unlock(&plum_sel_lock);
                    *out = v;
                    return i;
                }
            }
            pthread_mutex_unlock(&plum_sel_lock);
            return -1;
        }
    }
}

// Blocks until a value or EOF is available; NULL means drained EOF.
// The `while` (not `if`) is the
// standard guard against spurious wakeups, which pthread condition
// variables are explicitly permitted to produce.
void *channel_recv(long long handle) {
    plum_chan *c = (plum_chan *)(intptr_t)handle;
    if (!c) return NULL;
    pthread_mutex_lock(&c->lock);
    while (!c->head && c->senders) {
        pthread_cond_wait(&c->ready, &c->lock);
    }
    plum_chan_node *n = c->head;
    if (!n) { pthread_mutex_unlock(&c->lock); return NULL; }
    c->head = n->next;
    if (!c->head) c->tail = NULL;
    pthread_mutex_unlock(&c->lock);
    void *v = n->value;
    free(n);
    return v;
}

// One end of the channel has let go.
//
// Anything still QUEUED when the last receiver goes is undeliverable
// and holds references of its own -- so the drain
// releases each value through `rel` rather than just freeing boxes.
// `rel` is null for an element type that owns nothing.
void channel_release(long long handle, long long receiver, void (*rel)(void *)) {
    plum_chan *c = (plum_chan *)(intptr_t)handle;
    if (!c) return;
    pthread_mutex_lock(&c->lock);
    if (receiver) c->receivers--; else c->senders--;
    int closed = !receiver && !c->senders;
    int dead = !c->senders && !c->receivers;
    plum_chan_node *n = !c->receivers ? c->head : NULL;
    if (!c->receivers) { c->head = NULL; c->tail = NULL; }
    if (closed) pthread_cond_broadcast(&c->ready);
    pthread_mutex_unlock(&c->lock);
    if (closed) {
        pthread_mutex_lock(&plum_sel_lock);
        if (plum_sel_initialized) pthread_cond_broadcast(&plum_sel_ready);
        pthread_mutex_unlock(&plum_sel_lock);
    }
    // Run destructors outside both locks: payloads may own channel ends.
    while (n) {
        plum_chan_node *next = n->next;
        if (rel) rel(*(void **)n->value);
        free(n->value);
        free(n);
        n = next;
    }
    if (!dead) return;
    pthread_mutex_destroy(&c->lock);
    pthread_cond_destroy(&c->ready);
    free(c);
}
