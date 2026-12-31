# Shared state and reference cycles

## Decision

Use ordinary values for owned data. Use `Ref[T]` for a shared mutable
slot. A read returns an owned value and a write releases the old value.
Each operation is synchronized. A read followed by a write can race with
another writer.

Reference counts cannot reclaim an unreachable cycle. A closure stored
in a slot can retain that same slot. An array of children can retain
their parent through back pointers. Neither edge becomes weak on its own.

## Patterns available today

For a graph, give one collection ownership of the nodes. Store IDs for
links and use `Map.get` to return `None` after deletion. Assign fresh IDs
or include a generation number so a stale ID cannot resolve to a new node.
This costs a lookup and requires access to the owner. A bare integer
cannot provide the lifetime guarantees of a native weak reference.

For subscriptions, store an optional callback and clear the slot during
teardown, including cancellation. See the [tested example](../../LANGUAGE.md#shared-references-and-cycles)
and the [native leak regression](../../bootstrap/exec_corpus/refs/main.plum).
A callback that never runs needs a separate teardown path.

## When to revisit

Reopen the decision when a real application can repeatedly create and
drop a scene, request or subscription and show retained cells growing
after teardown. Include a minimal reproduction, allocation snapshots
and a leak report. Check for remaining owners and queued messages first.

If ID lookup or explicit teardown cannot express the lifetime safely,
evaluate a thread-safe weak upgrade returning `Option[T]`. If real cycles
remain common, prototype a collector limited to shared graphs. Measure
peak memory, pause time per frame and throughput against the same
workload. Require a configurable work budget and a freestanding opt-out
before considering a default change.
