from __future__ import annotations

import uvicorn

from asset_library.db.session import SessionLocal
from asset_library.services.config_service import get_active_config


def main() -> int:
    session = SessionLocal()
    try:
        config = get_active_config(session)
        host, port = config.api_host, config.api_port
    finally:
        session.close()
    uvicorn.run("asset_library.main:app", host=host, port=port, factory=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
