"""Allow `python3 -m vibegamepadctl ...` without installing."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
