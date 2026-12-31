from __future__ import annotations

import uvicorn


def bootstrap_main() -> int:
    from asset_library.bootstrap import main

    return main()


def api_main() -> int:
    from asset_library.db.session import SessionLocal
    from asset_library.services.config_service import get_active_config

    session = SessionLocal()
    try:
        config = get_active_config(session)
    finally:
        session.close()
    uvicorn.run("asset_library.main:app", host=config.api_host, port=config.api_port)
    return 0


def worker_main() -> int:
    from asset_library.workers.cli import main

    return main()
