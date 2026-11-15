#!/usr/bin/env python3
"""Patch for the Mem0 Hermes plugin (catalog 1.3.0): never drop a turn's sync.

Upstream `sync_turn` joins the previous sync thread for at most 5 s and, if it is still running,
RETURNS: that turn is never sent for extraction. One extraction on the local Gemma (~8K-token
prompt) takes longer than 5 s, and with llm-proxy holding provider calls until the user is idle
every sync outlives the next turn (llm-proxy /bg lane, PA_BG_IDLE). This replaces it with one worker draining a FIFO queue.

    mem0-patch-queue.py <home>/plugins/mem0/__init__.py      (idempotent; run by infra/mem0.sh)
"""
import pathlib
import sys

OLD = '''        with self._sync_lock:
            prev = self._sync_thread
        if prev and prev.is_alive():
            prev.join(timeout=5.0)
            if prev.is_alive():
                return
        with self._sync_lock:
            self._sync_thread = spawn_context_thread(_sync, name="mem0-sync")
            self._sync_thread.start()
'''
NEW = '''        # pa patch (infra/mem0-patch-queue.py): queue every turn, one worker, no drops
        import queue as _queue
        with self._sync_lock:
            q = getattr(self, "_sync_q", None)
            if q is None:
                q = self._sync_q = _queue.Queue()
            q.put(_sync)
            if self._sync_thread is not None and self._sync_thread.is_alive():
                return

            def _drain():
                while True:
                    with self._sync_lock:
                        try:
                            job = q.get_nowait()
                        except _queue.Empty:
                            self._sync_thread = None
                            return
                    job()

            self._sync_thread = spawn_context_thread(_drain, name="mem0-sync")
            self._sync_thread.start()
'''

p = pathlib.Path(sys.argv[1])
s = p.read_text()
if "pa patch (infra/mem0-patch-queue.py)" in s:
    print("already patched")
elif OLD in s:
    p.write_text(s.replace(OLD, NEW, 1))
    print("patched", p)
else:
    sys.exit("sync_turn does not look like plugin 1.3.0; not patched")
