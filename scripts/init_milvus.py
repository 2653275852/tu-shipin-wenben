from __future__ import annotations

from asset_library.db.session import SessionLocal
from asset_library.integrations.milvus_client import MilvusVectorClient
from asset_library.services.config_service import get_active_config


def main() -> int:
    session = SessionLocal()
    client = None
    try:
        config = get_active_config(session)
        client = MilvusVectorClient(config)
        client.ensure_collection()
    finally:
        if client is not None:
            client.close()
        session.close()
    print("Milvus collection is ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
