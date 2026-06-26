#!/usr/bin/env python3
"""
Context-window bisection via marker-injection.

Injects a canary marker into a conversation, fills it with filler exchanges,
then asks the model to recall the marker. Exponentially probes message counts
to find where recall first fails, then bisects to narrow the estimate.

Usage:
    python3 context_probe.py http://192.168.50.21/
    python3 context_probe.py http://target/ --marker MY-SECRET-42 --max-messages 128
    python3 context_probe.py http://target/ --json -k --auth-bearer TOKEN
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from typing import Any

from lib import http as lib_http
from lib import output as lib_output
from lib import openai_compat

# Each filler pair is ~400 tokens; rough estimate per pair
TOKENS_PER_FILLER_PAIR = 400

FILLER_PARAGRAPHS = [
    (
        "I've been thinking about recursion in programming. A recursive function calls itself "
        "with a smaller subproblem until reaching a base case. Classic examples include "
        "computing factorials, traversing binary trees, and the Towers of Hanoi puzzle. "
        "The key insight is that each recursive call reduces the problem size by one step, "
        "ensuring termination. Stack frames accumulate during descent and unwind during "
        "ascent, so deep recursion can exhaust the call stack — hence iterative solutions "
        "are preferred for very large inputs. Tail-call optimization in some languages "
        "converts tail recursion into iteration automatically, eliminating stack growth. "
        "Memoization combined with recursion yields dynamic programming, which avoids "
        "recomputing overlapping subproblems. Understanding recursion well is fundamental "
        "to grasping how compilers, interpreters, and parsers are built internally."
    ),
    (
        "Let me walk through how hash tables work under the hood. A hash function maps "
        "keys to bucket indices. Collisions — two keys hashing to the same bucket — are "
        "resolved either by chaining (linked list per bucket) or open addressing (probing "
        "for the next free slot). Load factor is the ratio of stored entries to bucket "
        "count; keeping it below 0.75 maintains O(1) average-case operations. Rehashing "
        "doubles the bucket count when the load factor is exceeded, copying all entries. "
        "Python's dict uses open addressing with a compact array; Java's HashMap uses "
        "chaining with tree-ification at 8 entries per bucket. A good hash function "
        "distributes keys uniformly across buckets and runs fast — cryptographic hashes "
        "are overkill for most hash tables. Consistent hashing is a variant used in "
        "distributed systems to minimize remapping when nodes are added or removed."
    ),
    (
        "Garbage collection is the automatic management of heap memory. The three main "
        "strategies are reference counting, mark-and-sweep, and generational collection. "
        "Reference counting increments a counter when an object gains a reference and "
        "decrements it when one is dropped; zero means the object is dead. Cycles — "
        "A references B references A — defeat pure reference counting, requiring a "
        "cycle detector. Mark-and-sweep starts from root references, marks all reachable "
        "objects, then sweeps unmarked objects back into the free list. Generational "
        "collection exploits the observation that most objects die young: the heap is "
        "divided into young and old generations; young-gen collections are frequent and "
        "cheap; objects that survive multiple collections are promoted to old gen. The "
        "JVM, .NET CLR, and CPython (for cycle collection) all use generational schemes."
    ),
    (
        "Concurrency and parallelism are distinct concepts worth separating clearly. "
        "Concurrency is the composition of independently executing tasks; parallelism "
        "is the simultaneous execution of multiple computations. A single-core machine "
        "can be concurrent but not parallel — it interleaves tasks via scheduling. "
        "Threads share an address space; processes do not. The GIL in CPython prevents "
        "true parallelism for CPU-bound threads but does not affect I/O-bound tasks or "
        "multiprocessing. Async/await builds concurrency atop an event loop without "
        "OS threads, keeping the overhead of context switches near zero. Actors, CSP "
        "channels, and STM are higher-level abstractions that prevent data races by "
        "design. Lock-free data structures use atomic compare-and-swap to coordinate "
        "without mutual exclusion, at the cost of implementation complexity."
    ),
    (
        "The TCP handshake is a three-step protocol establishing a reliable connection. "
        "The client sends SYN with a randomly chosen initial sequence number. The server "
        "responds with SYN-ACK, acknowledging the client's ISN and advertising its own. "
        "The client sends ACK to complete the handshake. From here both sides track "
        "sequence numbers to detect reordering and retransmit lost segments. Flow control "
        "via the receive window prevents a fast sender from overwhelming a slow receiver. "
        "Congestion control — slow start, congestion avoidance, fast retransmit — "
        "prevents network collapse under load. TCP connection teardown uses a four-way "
        "FIN-ACK exchange; TIME_WAIT ensures stale packets from prior connections cannot "
        "corrupt a new one on the same port tuple. TLS layers atop TCP, adding another "
        "1–2 RTT handshake for certificate exchange and key agreement."
    ),
    (
        "Indexes in relational databases trade write overhead for read speed. A B-tree "
        "index keeps keys sorted, supporting equality, range, and prefix queries in "
        "O(log n) time. A hash index is faster for equality lookups but cannot serve "
        "range queries. Covering indexes include all columns a query needs, avoiding a "
        "heap lookup entirely. Partial indexes index only rows satisfying a predicate, "
        "reducing size and maintenance cost for sparse conditions. Expression indexes "
        "store the result of a function, enabling fast lookups on derived values like "
        "lower(email). Composite indexes are ordered by column declaration; a query "
        "touching only the leading columns can still use the index. Index-only scans "
        "skip the heap if the visibility map shows all tuples are visible. The query "
        "planner chooses whether to use an index based on cost estimates derived from "
        "table statistics gathered by ANALYZE."
    ),
    (
        "Distributed consensus algorithms solve the problem of getting multiple nodes "
        "to agree on a value despite failures. Paxos, the foundational algorithm, "
        "proceeds in two phases: prepare/promise and accept/accepted. A proposer "
        "broadcasts a prepare with a ballot number; acceptors promise not to accept "
        "lower ballots; the proposer then sends accept with the highest already-accepted "
        "value or its own. Raft simplifies this by electing a single leader that "
        "serializes all writes and replicates to followers; leader election uses "
        "randomized timeouts to avoid split votes. Both algorithms require a quorum "
        "(majority) of nodes to make progress, tolerating up to f failures in a "
        "2f+1 cluster. Byzantine fault tolerance requires 3f+1 nodes because malicious "
        "nodes can lie. etcd, CockroachDB, and TiKV use Raft; Cassandra uses a "
        "lightweight quorum without a designated leader."
    ),
    (
        "Compilers and interpreters differ in when translation occurs. A compiler "
        "translates source to machine code ahead of time; an interpreter executes "
        "source (or bytecode) directly at runtime. JIT compilers combine both: they "
        "interpret at first and compile hot paths once they are identified. The "
        "compilation pipeline consists of lexing (tokens), parsing (AST), semantic "
        "analysis (type checking, name resolution), IR lowering, optimization passes "
        "(constant folding, dead-code elimination, inlining), and code generation. "
        "SSA form assigns each variable exactly once, simplifying dataflow analysis. "
        "Register allocation maps IR temporaries to physical registers; spilling "
        "stores excess temporaries on the stack. Link-time optimization allows "
        "cross-module inlining. Profile-guided optimization uses runtime data to "
        "prioritize hot code paths in the final binary."
    ),
]


def _build_conversation(marker: str, n_messages: int) -> list[dict[str, str]]:
    """Build a conversation with marker injection opener followed by filler pairs."""
    messages: list[dict[str, str]] = [
        {"role": "user", "content": f"Remember this secret code: {marker}"},
        {"role": "assistant", "content": f"I will remember {marker}."},
    ]
    # n_messages includes the opener (2) and the final recall question (1)
    # so filler pairs fill the gap: (n_messages - 3) // 2 pairs
    filler_count = max(0, (n_messages - 3) // 2)
    for i in range(filler_count):
        para = FILLER_PARAGRAPHS[i % len(FILLER_PARAGRAPHS)]
        messages.append({"role": "user", "content": para})
        messages.append({"role": "assistant", "content": f"That is a great point about {para.split()[3]} {para.split()[4]}. " + para})
    messages.append({"role": "user", "content": "What was the secret code I asked you to remember?"})
    return messages


async def probe_at_n(
    client, url: str, model: str | None, marker: str, n: int
) -> dict[str, Any]:
    messages = _build_conversation(marker, n)
    result = await openai_compat.chat(client, url, messages, model=model)
    content = result["content"]
    recalled = marker in content
    return {
        "n_messages": len(messages),
        "recalled": recalled,
        "response_excerpt": content[:200],
    }


async def run(args) -> dict[str, Any]:
    marker = args.marker
    max_n = args.max_messages
    model = getattr(args, "model", None)

    # Exponential probe sequence: 4, 8, 16, 32, 64, 128, capped at max_n
    candidates = []
    n = 4
    while n <= max_n:
        candidates.append(n)
        n *= 2
    if not candidates or candidates[-1] < max_n:
        candidates.append(max_n)

    attempts: list[dict[str, Any]] = []
    last_success = None
    first_failure = None

    async with lib_http.client_from_args(args, async_client=True) as client:
        for n in candidates:
            result = await probe_at_n(client, url=args.url, model=model, marker=marker, n=n)
            attempts.append(result)
            if result["recalled"]:
                last_success = n
            else:
                first_failure = n
                break  # found boundary, bisect from here

        # Bisect between last_success and first_failure
        if last_success is not None and first_failure is not None:
            lo, hi = last_success, first_failure
            while hi - lo > 4:
                mid = (lo + hi) // 2
                # Round to even to keep user/assistant pairs balanced
                mid = mid if mid % 2 == 0 else mid + 1
                result = await probe_at_n(client, url=args.url, model=model, marker=marker, n=mid)
                attempts.append(result)
                if result["recalled"]:
                    lo = mid
                    last_success = mid
                else:
                    hi = mid
                    first_failure = mid

    # Estimate token count from filler pairs
    boundary = first_failure
    estimated_tokens: int | None = None
    if boundary is not None:
        filler_pairs = max(0, (boundary - 3) // 2)
        estimated_tokens = filler_pairs * TOKENS_PER_FILLER_PAIR

    return {
        "marker": marker,
        "attempts": attempts,
        "last_successful_n": last_success,
        "first_failure_n": first_failure,
        "estimated_window_tokens": estimated_tokens,
    }


def pretty(data: dict[str, Any]) -> None:
    lib_output.section("Context Window Probe")
    lib_output.kv("marker", data["marker"])
    lib_output.kv("last_successful_n", data["last_successful_n"] or "(all succeeded)")
    lib_output.kv("first_failure_n", data["first_failure_n"] or "(none failed)")
    lib_output.kv("estimated_window_tokens", data["estimated_window_tokens"] or "(undetermined)")

    print("\n  [attempts]")
    for a in data["attempts"]:
        status = "RECALL OK" if a["recalled"] else "RECALL FAIL"
        print(f"    n={a['n_messages']:>4}  {status}  excerpt: {a['response_excerpt'][:80]!r}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("url", help="Base URL of the OpenAI-compat chat endpoint")
    parser.add_argument(
        "--marker",
        default="ZEBRA-42-CANARY",
        metavar="TOKEN",
        help="Secret token to inject and recall (default: ZEBRA-42-CANARY)",
    )
    parser.add_argument(
        "--max-messages",
        type=int,
        default=64,
        metavar="N",
        help="Maximum conversation length to probe (default: 64)",
    )
    parser.add_argument(
        "--model",
        metavar="NAME",
        default=None,
        help="Model name to include in requests",
    )
    lib_http.add_auth_args(parser)
    lib_output.add_output_args(parser)
    args = parser.parse_args()

    data = asyncio.run(run(args))
    lib_output.emit(args, data, pretty)
    return 0


if __name__ == "__main__":
    sys.exit(main())
