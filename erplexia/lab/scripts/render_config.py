#!/usr/bin/env python3
"""Render the gateway config template from environment variables.

  python3 render_config.py config/gateway.readonly.template.json runtime/config.json

Fails if a ${VAR} is missing or empty, writes the result with mode 0600 and
never prints secret values.
"""
import json
import os
import re
import stat
import sys

PATTERN = re.compile(r"\$\{([A-Z0-9_]+)\}")


def main(src: str, dst: str) -> int:
    text = open(src, encoding="utf-8").read()
    names = sorted(set(PATTERN.findall(text)))
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        print("faltan variables: " + ", ".join(missing), file=sys.stderr)
        return 2
    rendered = PATTERN.sub(lambda m: json.dumps(os.environ[m.group(1)])[1:-1], text)
    json.loads(rendered)  # must stay valid JSON
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    fd = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(rendered)
    print(f"ok: {dst} ({len(names)} variables, modo 600)")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
