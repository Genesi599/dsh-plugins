# -*- coding: utf-8 -*-
"""ZCode hook dispatcher: run multiple Hub hook scripts inside ONE process.

Why: ZCode configuration hooks spawn one process per registration; 18
UserPromptSubmit + 8 PreToolUse checks at ~57 ms Windows/Python startup each
adds ~1.0 s to every prompt and ~0.45 s to every tool call.  This dispatcher
reads the hook payload once, runs each registered script's main() in-process
(simulated stdin/stdout), and emits a single merged, schema-strict JSON —
same checks, same order, same decisions, one spawn.

Usage (registered in ~/.zcode/cli/config.json as a process hook):
    zcode_hook_dispatcher.py <EventName> <script1.py> [script2.py ...]

Merging rules (match native per-hook semantics):
- any sub-script block/deny  -> dispatcher emits that block payload verbatim,
  exit 0 (JSON decision path, same as the script's own output today);
- any sub-script exit code 2 -> dispatcher writes its captured stderr and
  exits 2 (native "block with reason" path);
- any additionalContext      -> joined with a separator into top-level
  additionalContext (accepted for every event);
- otherwise                  -> no output, exit 0.

Scripts doing live external calls (hpc_parallel_check.py ssh preflight) must
stay registered as their own process hook, NOT in a dispatcher list.
"""
import importlib.util
import io
import json
import sys
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

try:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass

SEP = "\n\n---\n\n"


class _In:
    """StringIO stdin stand-in: scripts call read()/reconfigure()/.buffer."""

    def __init__(self, text: str):
        self._io = io.StringIO(text)

    def read(self, *args):
        return self._io.read(*args)

    def readline(self, *args):
        return self._io.readline(*args)

    def readlines(self):
        return self._io.readlines()

    @property
    def buffer(self):
        return io.BytesIO(self._io.getvalue().encode("utf-8"))

    def reconfigure(self, **kwargs):
        pass

    def close(self):
        pass


class _Out:
    """Capture stdout/stderr text; tolerate reconfigure() and .buffer."""

    def __init__(self):
        self._io = io.StringIO()

    def write(self, s):
        return self._io.write(s)

    def writelines(self, lines):
        for line in lines:
            self._io.write(line)

    def flush(self):
        pass

    @property
    def buffer(self):
        class _BW:
            def write(self, b):
                self.last = b

            last = b""

        return _BW()

    def reconfigure(self, **kwargs):
        pass

    def getvalue(self):
        return self._io.getvalue()

    def close(self):
        pass


def run_script(path: str, payload_text: str):
    """Run one hook script's main() with simulated streams.

    Returns (exit_code, stdout_text, stderr_text).  exit_code is 0 on normal
    completion, the caught SystemExit code when the script calls sys.exit(),
    or 70 on an unexpected exception (isolated; other scripts still run).
    """
    spec = importlib.util.spec_from_file_location(Path(path).stem, path)
    module = importlib.util.module_from_spec(spec)
    out, err = _Out(), _Out()
    old = (sys.stdin, sys.stdout, sys.stderr, sys.argv)
    code = 0
    try:
        # argv must look like `python script.py` — some hooks (post_turn_curator)
        # parse args at module top level and would otherwise see our own argv
        sys.stdin, sys.stdout, sys.stderr, sys.argv = _In(payload_text), out, err, [str(path)]
        try:
            spec.loader.exec_module(module)  # top-level defs/constants only
            module.main()
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 0
        except Exception as exc:  # one broken script must not kill the rest
            code = 70
            err.write(f"[dispatcher] {Path(path).name} raised {type(exc).__name__}: {exc}\n")
    finally:
        sys.stdin, sys.stdout, sys.stderr, sys.argv = old
    return code, out.getvalue(), err.getvalue()


def _extract(stdout_text: str):
    """Return (additional_context, block_payload) from one script's stdout."""
    if not stdout_text.strip():
        return None, None
    try:
        data = json.loads(stdout_text)
    except Exception:
        return None, None
    nested = data.get("hookSpecificOutput") or {}
    if data.get("decision") == "block" or nested.get("permissionDecision") == "deny":
        return None, data
    ctx = data.get("additionalContext") or data.get("additional_context") or nested.get("additionalContext")
    return (ctx if isinstance(ctx, str) and ctx.strip() else None), None


def main() -> int:
    if len(sys.argv) < 3:
        sys.stderr.write("[dispatcher] usage: zcode_hook_dispatcher.py <EventName> <script.py> [...]\n")
        return 64
    event = sys.argv[1]
    scripts = sys.argv[2:]
    payload_text = sys.stdin.read()

    contexts = []
    for script in scripts:
        code, out, err = run_script(script, payload_text)
        if code == 2:  # native block-with-stderr path, e.g. memory_size_check
            if err.strip():  # raw passthrough: this text IS the block reason
                sys.stderr.write(err)
            return 2
        if err.strip():  # other diagnostics: prefixed, visible in hook logs
            sys.stderr.write(f"[dispatcher:{Path(script).name}] {err}")
        ctx, block = _extract(out)
        if block is not None:
            print(json.dumps(block, ensure_ascii=False))
            return 0
        if ctx:
            contexts.append(ctx)

    if contexts:
        print(json.dumps({"additionalContext": SEP.join(contexts)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
