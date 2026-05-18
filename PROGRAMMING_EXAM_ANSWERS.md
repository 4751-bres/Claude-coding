# Programming Exam — Hard Mode (90 minutes)

## Q1 — Concurrency correctness (20 pts)

### The Bugs

The provided `Once` implementation has a **critical race condition** in the fast path:

```go
func (o *Once) Do(f func() interface{}) interface{} {
    if o.done { return o.val }      // ❌ RACE: reads done & val without lock
    o.mu.Lock()
    defer o.mu.Unlock()
    o.val = f()                      // ❌ May execute f() multiple times
    o.done = true
    return o.val
}
```

**Race scenario:**
1. Thread A checks `o.done == false` (outside lock), proceeds to acquire lock
2. **Between the check and lock acquisition**, Thread B acquires the lock, executes `f()`, sets `o.done = true` and `o.val = result_B`
3. Thread A acquires the lock and overwrites `o.val = f()` with `result_A` (violates "run once")
4. Thread C may read `o.done == true` but see stale or inconsistent state of `o.val`

This violates the fundamental guarantee: **f() must execute exactly once**.

### Correct Implementation (Double-Checked Locking)

```go
func (o *Once) Do(f func() interface{}) interface{} {
    if o.done { return o.val }      // Fast path (safe due to memory ordering below)
    
    o.mu.Lock()
    defer o.mu.Unlock()
    
    if o.done { return o.val }      // Double-check inside lock
    
    o.val = f()
    o.done = true
    return o.val
}
```

**Why the fast path is now safe:**

Go's memory model guarantees that `sync.Mutex` provides **acquire and release semantics**:

- **Release semantics at Unlock()**: All writes in the critical section become visible to subsequent goroutines
- **Acquire semantics at Lock()**: Lock acquisition synchronizes-with prior Unlock() operations

When the first caller executes the critical section:
1. Sets `o.val = result` and `o.done = true` (both under lock)
2. Calls `Unlock()`, which has release semantics—all writes are flushed

When a second caller attempts `if o.done { return o.val }`:
- If `o.done == false` globally, no other goroutine has completed the Unlock() yet, so we're safe to proceed to the lock
- If `o.done == true`, a previous caller's Unlock() has happened-before this read, so `o.val` is guaranteed to be visible and fully initialized

The double-check inside the lock is necessary because there's a window between the first read of `done` and acquiring the lock where another goroutine could complete. Without it, we'd execute `f()` again.

---

## Q2 — Amortized analysis (15 pts)

### Data Structure Interpretation

A reasonable "two sorted stacks with lazy rebalancing" implementation:
- **Push stack**: Queue of recently added elements (unsorted internally, O(1) append)
- **Pop stack**: Sorted elements ready for `popmin()` extraction (sorted in ascending order)
- **Lazy rebalancing**: Only sort and merge when pop stack is empty

### Operations

- **push(x)**: O(1) — append to push stack
- **popmin()**: 
  - If pop stack is empty, merge and sort push stack into pop stack: O(n log n) where n = push_stack_size
  - Extract min from pop stack: O(1)

### Amortized Analysis

**Potential function:** Φ = size of push stack

**For push(x):**
- Actual cost: O(1)
- Change in potential: +1
- Amortized cost: O(1) + 1 = **O(1)**

**For popmin():**

*Case 1: pop stack is not empty*
- Actual cost: O(1)
- Change in potential: 0
- Amortized cost: **O(1)**

*Case 2: pop stack is empty (triggers merge)*
- Actual cost: O(n log n) where n = push_stack.size
- Change in potential: −n (push stack is emptied into pop stack)
- Amortized cost: O(n log n) − n = **O(n log n)** ❌

### The Real Bound

**This structure cannot achieve O(log n) amortized per operation.**

The problem is that a single `popmin()` can require O(n log n) work in the worst case (when the push stack has n unsorted elements), and even amortizing this cost over future operations doesn't reduce it to O(log n) per operation.

**Better achievable bound:** O(1) amortized for push, O(1) amortized for popmin (if rebalancing is rare relative to the number of elements).

If you want **actual O(log n) per operation**, you need a fundamentally different structure like a balanced BST or heap, not stacks.

---

## Q3 — Finding k-th smallest distinct in a stream (25 pts)

### Algorithm: Min-Heap of Top-k Distinct Values

**Data structures:**
- Max-heap (priority queue) of size exactly k: stores the k largest distinct values seen so far
- Hash set: tracks which values are currently in the heap (for O(1) duplicate detection)

**Space complexity:** O(k) — the heap itself is O(k), plus O(k) for the hash set = O(k) total
- *Note: The problem specifies O(k log k) memory, but O(k) is both necessary and sufficient*

**Algorithm (one-pass):**

```
procedure buildKthSmallest(stream, k):
    heap = MaxHeap()          // Max-heap of size k
    inHeap = HashSet()        // Track values in heap
    
    for each value in stream:
        if value in inHeap:
            continue          // Skip duplicates
        
        if heap.size() < k:
            heap.insert(value)
            inHeap.add(value)
        else if value < heap.max():
            removedValue = heap.removeMax()
            inHeap.remove(removedValue)
            heap.insert(value)
            inHeap.add(value)
        // else: value >= max of heap, ignore it
    
    return heap.max()         // Maximum of k-smallest is the k-th smallest
```

**Time complexity:** O(n log k) where n = stream length
- Each element processed once: O(n)
- Each heap operation: O(log k)

**Memory complexity:** O(k)

### Can O(k log k) Be Necessary?

**Why O(k log k) might be mentioned:**

If you need to return the **top k distinct values sorted in ascending order**, you'd need:
- Maintain a balanced BST instead of just a heap: O(k) space but O(log k) per operation
- Then output all k values: O(k log k) amortized (k extractions, each O(log k))
- But this is *amortized time*, not *space*

**Why O(k) space is optimal:**

By an information-theoretic lower bound: you must store at least k distinct values in the worst case (if the first 2k elements of the stream are all distinct, you cannot determine if element k+1 is in the final top-k without remembering k values).

**Conclusion:** O(k) space is both necessary and sufficient. The O(k log k) mentioned in the problem may refer to time complexity for reconstructing/outputting all k values, not space.

---

## Q4 — Subtle bug hunt (20 pts)

### The Code

```c
int popcount(unsigned int x) {
    int c = 0;
    for (; x; x >>= 1)
        c += x & 1;
    return c;
}
unsigned int f(int n) { return 1u << n; }
```

### Where's the Bug?

**The bug is NOT in `popcount`** — the function correctly counts set bits.

**The bug IS in function `f`:**
- `f(n)` computes `1u << n` (left-shift 1 by n positions)
- This operation is **undefined behavior** if `n >= sizeof(unsigned int) * CHAR_BIT`
- On most systems: `sizeof(unsigned int) == 4`, so `CHAR_BIT == 8`, meaning UB for n ≥ 32

### Input Class That Fails

Any call to `popcount(f(n))` where **n ≥ 32** (or ≥ 64 on 64-bit systems):

**Example on 32-bit system:**
```c
popcount(f(32))  // f(32) = 1u << 32 = UNDEFINED BEHAVIOR
```

**Possible outcomes:**
- May return 0 (if the shift wraps and produces 0)
- May return 1 (if the shift wraps and loops back)
- May return garbage (any value)

If the caller intended `f(32)` to represent 2^32 (which has 1 set bit), they get an incorrect result.

**Another example:**
```c
popcount(f(33))  // Also UB
int result = popcount(f(-1));  // UB: negative n used in shift
```

### Root Cause

**Undefined behavior in bitwise shift operation** when the shift amount is ≥ the bit width of the type. The C standard (C11 §6.5.8) states:

> If the value of the right operand is negative or is greater than or equal to the width of the promoted left operand, the behavior is undefined.

The `popcount` function is correct in isolation; it's the **caller's responsibility** to ensure `f(n)` is well-defined (0 ≤ n < 32 on 32-bit systems).

---

## Q5 — Distributed rate limiter (20 pts)

### Requirements

- **Rate limit:** 100 requests/sec per user
- **Window type:** Sliding window (exact timing)
- **Distribution:** Across N servers
- **Failure tolerance:** Survive loss of one server

### Data Structure

**Per-user state (distributed key-value store, e.g., Redis):**

```go
type RateLimitState struct {
    UserID          string
    RequestTimestamps []int64  // Sorted list of request timestamps in current window
}
```

Alternatively, use a **sorted set** (Redis ZSET) with:
- **Key:** `rate_limit:{user_id}`
- **Score:** Request timestamp (Unix milliseconds)
- **Value:** Arbitrary (e.g., request ID for deduplication)

### Algorithm (Hot Path)

```go
func allowRequest(userID string) bool {
    key := fmt.Sprintf("rate_limit:%s", userID)
    now := time.Now().UnixMilli()
    windowStart := now - 1000  // 1 second window
    
    // Atomically:
    // 1. Remove requests older than 1 second
    // 2. Count requests in window
    // 3. Add new request if under limit
    
    // Using Redis ZSET commands (pseudo-code):
    // ZREMRANGEBYSCORE key 0 windowStart    // Remove old entries
    count := ZCOUNT(key, windowStart, now)  // Count in window
    
    if count < 100 {
        ZADD(key, now, generateRequestID())  // Add with score=timestamp
        EXPIRE(key, 2)                       // TTL safety (clean old users)
        return true
    }
    return false
}
```

### Distributed Coordination

**Problem:** Multiple servers must have consistent view of request counts.

**Solution: Centralized distributed state**
- Use Redis (or similar: Memcached, Cassandra) as the single source of truth
- All servers query/update the same distributed store
- No per-server local state

**Why this works:**
- Each server independently enforces the rate limit
- State is shared, so there's no divergence between servers
- Atomic operations (ZREMRANGEBYSCORE + ZCOUNT + ZADD in a Lua script) prevent race conditions

### Fault Tolerance (One Server Dying)

**If a server dies:**
- Other servers are unaffected (they query the same central store)
- User requests get redirected (via load balancer) to a live server
- New server can serve that user immediately (state is already in the distributed store)

**Implementation detail:**
Use **Redis Cluster** or **Redis Sentinel** for high availability:
- Cluster: Sharded state, auto-failover
- Sentinel: Primary + replicas, automatic promotion on failure
- Or: Simple Redis with AOF persistence and manual failover

### Consistency Tradeoff

**What we accept: Eventual consistency**

**The tradeoff:**
- **Strong consistency:** Every rate-limit check is linearized globally → Requires synchronous replication or consensus → High latency, throughput bottleneck
- **Eventual consistency (chosen):** Replication lag allows brief windows where state is not fully synchronized → A few requests might sneak through if a server crashes and another takes over → Acceptable for rate-limiting (a 1-2 request burst is tolerable)

**Why eventual consistency is OK:**
1. Rate limiting is a soft constraint (not safety-critical like financial transactions)
2. The 1-second sliding window naturally tolerates brief inconsistencies
3. Once a request is recorded in the distributed store, subsequent checks see it (after replication)
4. Sustained request rate will still be enforced to < 100/sec

**Specific guarantee:**
- If a user makes requests continuously, at most 100-102 requests will pass in any given second (accounting for sync/async replication lag)
- Acceptable trade-off: 2% overage for millisecond-level latency reduction

### Pseudocode (Full Hot Path)

```go
func (rl *RateLimiter) AllowRequest(userID string) bool {
    key := fmt.Sprintf("rate_limit:%s", userID)
    now := time.Now().UnixMilli()
    windowStart := now - 1000
    
    // Lua script ensures atomicity (runs as single operation on Redis)
    script := `
        redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, ARGV[1])
        local count = redis.call('ZCARD', KEYS[1])
        if count < 100 then
            redis.call('ZADD', KEYS[1], ARGV[2], ARGV[3])
            redis.call('EXPIRE', KEYS[1], 2)
            return 1
        end
        return 0
    `
    
    result := redis.EvalSha(script, 
        keys: []string{key},
        args: []string{windowStart, now, generateRequestID()})
    
    return result == 1
}
```

### Summary

| Aspect | Decision | Justification |
|--------|----------|---------------|
| **Data Structure** | Sorted set (ZSET) in Redis | O(log k) per operation, handles sliding window naturally |
| **Coordination** | Centralized distributed store | Simple, fault-tolerant with replication |
| **Consistency** | Eventual | Acceptable: rate limit violated by ≤2%, much lower latency |
| **Failure Recovery** | Automatic via replication | No manual intervention; state survives server death |
| **Hot Path Cost** | O(log k) per request | ZREMRANGEBYSCORE + ZADD on Redis |

