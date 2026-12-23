"""Sandbox entrypoint: copy PREDICTED.json to /output (offline)."""
import os
import shutil
import sys


def main() -> int:
    bot_dir = os.environ.get("MAKEFUN_BOT_DIR", "/bot")
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    try:
        shutil.copyfile(os.path.join(bot_dir, "PREDICTED.json"),
                        os.path.join(out_dir, "PREDICTED.json"))
    except OSError as exc:
        print(f"copy failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
