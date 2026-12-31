from __future__ import annotations

import logging
import signal

from asset_library.workers.runner import WorkerRunner


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    runner = WorkerRunner()
    signal.signal(signal.SIGINT, lambda *_: runner.stop())
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, lambda *_: runner.stop())
    runner.run_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
