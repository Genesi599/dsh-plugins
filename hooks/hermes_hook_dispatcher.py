#!/usr/bin/env python
"""Batch dispatcher for Hermes shell hooks: one process per EVENT, not per check.

Replaces N registrations of ``hermes_hook_adapter.py --target X`` (each of
which spawns an adapter process AND a child script process) with a single
process that runs every target in-process.  Payload translation and response
mapping are reused from the adapter, so each check receives the exact shared
payload it receives today and Hermes receives the same ``{"context": ...}`` /
``{"action": "block", ...}`` JSON.

Usage (registered per event in Hermes config.yaml):
    hermes_hook_dispatcher.py --event pre_llm_call --targets a,b,c

Merging (matches per-adapter semantics):
- any target exits 2  -> forward its stderr (the reason), print {}, exit 2;
- any block response  -> print that block JSON verbatim, exit 0;
- any context output  -> print {"context": joined-with-separator};
- otherwise           -> print {}.

Targets doing live external calls (hpc-parallel ssh preflight) must stay on
their own hermes_hook_adapter.py line, never inside a --targets list.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hermes_hook_adapter import TARGETS, _configure_stdio, _read_payload, to_shared_payload, to_hermes_response
from zcode_hook_dispatcher import run_script

SEP = "\n\n---\n\n"


def main() -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser()
    parser.add_argument("--event", required=True)
    parser.add_argument("--targets", required=True, help="comma-separated TARGETS names, run in order")
    args = parser.parse_args()

    names = [name.strip() for name in args.targets.split(",") if name.strip()]
    unknown = [name for name in names if name not in TARGETS]
    if unknown:
        print(json.dumps({"dispatcher_error": f"unknown targets: {unknown}"}))
        return 1

    payload = _read_payload()
    payload["hook_event_name"] = args.event  # dispatcher is the event source now
    payload_text = json.dumps(to_shared_payload(payload), ensure_ascii=False)

    contexts = []
    for name in names:
        script = Path(__file__).with_name(TARGETS[name])
        code, out, err = run_script(str(script), payload_text)
        if code == 2:  # e.g. memory-size over limit: stderr IS the reason
            if err.strip():
                sys.stderr.write(err)
            print(json.dumps({}))
            return 2
        if err.strip():  # other diagnostics: prefixed, visible in hook logs
            sys.stderr.write(f"[hermes-dispatcher:{name}] {err}")
        response = to_hermes_response(out)
        if response.get("action") == "block":
            print(json.dumps(response, ensure_ascii=False))
            return 0
        context = response.get("context")
        if isinstance(context, str) and context.strip():
            contexts.append(context)

    print(json.dumps({"context": SEP.join(contexts)} if contexts else {}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
