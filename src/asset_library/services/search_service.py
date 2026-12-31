from __future__ import annotations

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from asset_library.db.models import Asset, AssetTag, AssetVersion, ContentTarget
from asset_library.domain.types import AuthContext, RuntimeConfig, VectorHit
from asset_library.integrations.bge_m3_client import BgeM3Client
from asset_library.integrations.milvus_client import MilvusVectorClient
from asset_library.schemas.assets import SearchFilters, SearchItem, SearchResponse
from asset_library.services.authorization_service import assert_asset_authorized


class SearchService:
    def __init__(self, config: RuntimeConfig):
        self.config = config
        self.bge = None
        self.milvus = None

    def close(self) -> None:
        if self.bge is not None:
            self.bge.close()
        if self.milvus is not None:
            self.milvus.close()

    def search(
        self,
        session: Session,
        context: AuthContext,
        query: str | None,
        filters: SearchFilters,
        limit: int,
    ) -> SearchResponse:
        if query and query.strip():
            return SearchResponse(
                items=self._vector_search(session, context, query.strip(), filters, limit)
            )
        return SearchResponse(items=self._sql_search(session, context, filters, limit))

    def _vector_search(
        self,
        session: Session,
        context: AuthContext,
        query: str,
        filters: SearchFilters,
        limit: int,
    ) -> list[SearchItem]:
        self.bge = self.bge or BgeM3Client(self.config)
        self.milvus = self.milvus or MilvusVectorClient(self.config)
        vectors = self.bge.embed_texts([query])
        count = max(limit * 20, 100)
        while True:
            hits = self.milvus.dense_search(vectors[0], context.tenant_id, filters.type, count)
            results = self._hydrate_hits(session, context, hits, filters, limit)
            if len(results) >= limit or len(hits) < count or count >= 16384:
                return results
            count = min(count * 2, 16384)

    def _hydrate_hits(
        self,
        session: Session,
        context: AuthContext,
        hits: list[VectorHit],
        filters: SearchFilters,
        limit: int,
    ) -> list[SearchItem]:
        results: list[SearchItem] = []
        seen_parent: dict[tuple[str, str], SearchItem] = {}
        for hit in hits:
            asset = session.scalar(
                select(Asset).where(
                    Asset.id == hit.asset_id,
                    Asset.tenant_id == context.tenant_id,
                    Asset.project_id == context.project_id,
                    Asset.active_version_id == hit.version_id,
                )
            )
            if (
                asset is None
                or not _authorized(session, context, asset)
                or not _asset_matches(session, asset, filters)
            ):
                continue
            target = session.scalar(
                select(ContentTarget).where(
                    ContentTarget.version_id == hit.version_id,
                    ContentTarget.target_id == hit.target_id,
                )
            )
            if target is None:
                continue
            item = _item_from_target(session, asset, target, hit.distance)
            if target.parent_id and asset.asset_type == "text":
                parent_key = (asset.id, target.parent_id)
                prior = seen_parent.get(parent_key)
                if prior:
                    if (item.score or 0) > (prior.score or 0):
                        results[results.index(prior)] = item
                        seen_parent[parent_key] = item
                    continue
                seen_parent[parent_key] = item
            results.append(item)
            if len(results) >= limit:
                break
        return results

    def _sql_search(
        self,
        session: Session,
        context: AuthContext,
        filters: SearchFilters,
        limit: int,
    ) -> list[SearchItem]:
        stmt = select(Asset).where(
            Asset.tenant_id == context.tenant_id,
            Asset.project_id == context.project_id,
            Asset.active_version_id.is_not(None),
        )
        if filters.type:
            stmt = stmt.where(Asset.asset_type == filters.type)
        stmt = stmt.order_by(Asset.created_at.desc(), Asset.id.desc())
        result: list[SearchItem] = []
        cursor = None
        while len(result) < limit:
            page = stmt
            if cursor:
                page = page.where(
                    or_(
                        Asset.created_at < cursor[0],
                        (Asset.created_at == cursor[0]) & (Asset.id < cursor[1]),
                    )
                )
            candidates = session.scalars(page.limit(200)).all()
            if not candidates:
                break
            for asset in candidates:
                if not _authorized(session, context, asset) or not _asset_matches(
                    session, asset, filters
                ):
                    continue
                target = session.scalar(
                    select(ContentTarget)
                    .where(ContentTarget.version_id == asset.active_version_id)
                    .order_by(ContentTarget.order_index)
                    .limit(1)
                )
                result.append(_item_from_target(session, asset, target, None))
                if len(result) >= limit:
                    break
            cursor = (candidates[-1].created_at, candidates[-1].id)
            if len(candidates) < 200:
                break
        return result


def _authorized(session, context, asset):
    try:
        assert_asset_authorized(session, context, asset)
        return True
    except PermissionError:
        return False


def _asset_matches(session: Session, asset: Asset, filters: SearchFilters) -> bool:
    if filters.type and asset.asset_type != filters.type:
        return False
    if filters.tag_ids:
        found = set(
            session.scalars(
                select(AssetTag.tag_id).where(
                    AssetTag.asset_id == asset.id,
                    AssetTag.tag_id.in_(filters.tag_ids),
                )
            ).all()
        )
        if not set(filters.tag_ids).issubset(found):
            return False
    version = session.get(AssetVersion, asset.active_version_id)
    metadata = dict(version.metadata_json or {}) if version else {}
    if filters.ratio_class and metadata.get("ratio_class") != filters.ratio_class:
        return False
    if (
        filters.actual_ratio_class
        and metadata.get("actual_ratio_class") != filters.actual_ratio_class
    ):
        return False
    if filters.audio_kind and metadata.get("audio_kind") != filters.audio_kind:
        return False
    if filters.voice_gender and metadata.get("voice_gender") != filters.voice_gender:
        return False
    people = _names(
        metadata.get("speakers") if asset.asset_type == "audio" else metadata.get("people")
    )
    places = _names(metadata.get("places"))
    if any(name.casefold() not in people for name in filters.person_names):
        return False
    if any(location.casefold() not in places for location in filters.locations):
        return False
    return True


def _names(values):
    result = set()
    if not isinstance(values, list):
        return result
    for value in values:
        if isinstance(value, str):
            result.add(value.casefold())
        elif isinstance(value, dict):
            for key in ("name", "display_name", "person_name", "location_name"):
                if isinstance(value.get(key), str):
                    result.add(value[key].casefold())
    return result


def _item_from_target(
    session: Session,
    asset: Asset,
    target: ContentTarget | None,
    score: float | None,
) -> SearchItem:
    tags = list(session.scalars(select(AssetTag.tag_id).where(AssetTag.asset_id == asset.id)).all())
    if target is None:
        return SearchItem(
            asset_id=asset.id,
            type=asset.asset_type,
            title=asset.title,
            version=asset.active_version_id,
            tag_ids=tags,
            score=score,
        )
    return SearchItem(
        asset_id=asset.id,
        type=asset.asset_type,
        title=asset.title,
        version=target.version_id,
        tag_ids=tags,
        score=score,
        target_type=target.target_type,
        excerpt=target.text[:1200],
        start_ms=target.start_ms,
        end_ms=target.end_ms,
        parent_id=target.parent_id,
        child_id=target.child_id,
        heading_path=target.heading_path,
        start_char=target.start_char,
        end_char=target.end_char,
        metadata=dict(target.metadata_json or {}),
    )
