"""Compatibility entry point for the packaged bootstrap command."""

from asset_library.bootstrap import bootstrap, main

__all__ = ["bootstrap", "main"]


if __name__ == "__main__":
    raise SystemExit(main())
