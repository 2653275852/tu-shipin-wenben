from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from pymilvus import DataType, MilvusClient

from asset_library.domain.types import RuntimeConfig, VectorHit


class MilvusVectorError(RuntimeError):
    """Raised when Milvus cannot create, write, copy, or query vectors."""


class MilvusVectorClient:
    def __init__(self, config: RuntimeConfig, client: Any | None = None) -> None:
        self.config = config
        self._client = client or MilvusClient(
            uri=config.milvus_uri,
            token=config.milvus_token or None,
        )
        self._owns_client = client is None

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    @property
    def collection_name(self) -> str:
        return self.config.milvus_collection

    def ensure_collection(self) -> None:
        try:
            if self._client.has_collection(self.collection_name):
                self._validate_collection()
                return
            schema = self._client.create_schema(auto_id=False, enable_dynamic_field=False)
            schema.add_field("pk", DataType.VARCHAR, is_primary=True, max_length=512)
            for field_name in (
                "tenant_id",
                "asset_id",
                "asset_type",
                "version_id",
                "target_id",
                "target_type",
            ):
                schema.add_field(
                    field_name,
                    DataType.VARCHAR,
                    max_length=255 if field_name == "target_id" else 128,
                )
            schema.add_field("dense_vector", DataType.FLOAT_VECTOR, dim=self.config.dense_dimension)
            indexes = self._client.prepare_index_params()
            indexes.add_index(
                field_name="dense_vector",
                index_type="AUTOINDEX",
                metric_type="COSINE",
            )
            indexes.add_index(field_name="tenant_id", index_type="INVERTED")
            indexes.add_index(field_name="asset_type", index_type="INVERTED")
            self._client.create_collection(
                collection_name=self.collection_name,
                schema=schema,
                index_params=indexes,
                consistency_level="Strong",
            )
        except MilvusVectorError:
            raise
        except Exception as exc:  # SDK exposes several transport and schema exceptions.
            raise MilvusVectorError("Milvus collection initialization failed") from exc

    def _validate_collection(self) -> None:
        description = self._client.describe_collection(collection_name=self.collection_name)
        fields = {item.get("name"): item for item in description.get("fields", [])}
        vector = fields.get("dense_vector")
        if (
            vector is None
            or int(vector.get("params", {}).get("dim", 0)) != self.config.dense_dimension
        ):
            raise MilvusVectorError("Milvus collection vector dimension differs from configuration")
        required = {
            "pk",
            "tenant_id",
            "asset_id",
            "asset_type",
            "version_id",
            "target_id",
            "target_type",
        }
        if not required.issubset(fields):
            raise MilvusVectorError("Milvus collection is missing required scalar fields")
        for name, minimum in (("pk", 292), ("target_id", 255)):
            if int(fields[name].get("params", {}).get("max_length", 0)) < minimum:
                raise MilvusVectorError(
                    "Milvus collection string fields are too short for asset target IDs"
                )

    def upsert_targets(
        self,
        records: Sequence[dict[str, Any]],
        *,
        version_id: str | None = None,
    ) -> None:
        if not records:
            return
        entities: list[dict[str, Any]] = []
        for record in records:
            current_version = str(record.get("version_id") or version_id or "")
            target_id = str(record.get("target_id") or "")
            vector = record.get("dense_vector")
            if not current_version or not target_id:
                raise ValueError("Milvus vector record requires version_id and target_id")
            if not isinstance(vector, Sequence) or len(vector) != self.config.dense_dimension:
                raise ValueError(f"Milvus vector dimension must be {self.config.dense_dimension}")
            normalized = [float(value) for value in vector]
            if not all(math.isfinite(value) for value in normalized):
                raise ValueError("Milvus vectors must contain only finite numbers")
            if len(target_id.encode("utf-8")) > 255 or len(current_version.encode("utf-8")) > 36:
                raise ValueError("Milvus vector record identifiers exceed supported lengths")
            entities.append(
                {
                    "pk": self.primary_key(current_version, target_id),
                    "tenant_id": str(record["tenant_id"]),
                    "asset_id": str(record["asset_id"]),
                    "asset_type": str(record["asset_type"]),
                    "version_id": current_version,
                    "target_id": target_id,
                    "target_type": str(record["target_type"]),
                    "dense_vector": normalized,
                }
            )
        try:
            self._client.upsert(collection_name=self.collection_name, data=entities)
        except Exception as exc:
            raise MilvusVectorError("Milvus vector upsert failed") from exc

    def copy_targets_to_version(
        self,
        old_version_id: str,
        new_version_id: str,
        target_ids: list[str],
    ) -> None:
        if not target_ids:
            return
        expression = (
            f'version_id == "{self._escape(old_version_id)}" and '
            f"target_id in [{', '.join(self._literal(value) for value in target_ids)}]"
        )
        try:
            rows = self._query_all(
                expression,
                output_fields=[
                    "tenant_id",
                    "asset_id",
                    "asset_type",
                    "version_id",
                    "target_id",
                    "target_type",
                    "dense_vector",
                ],
            )
            found_ids = {str(row["target_id"]) for row in rows}
            missing = set(target_ids) - found_ids
            if missing:
                raise MilvusVectorError(
                    f"Cannot copy targets missing from prior version: {sorted(missing)}"
                )
            copied = []
            for row in rows:
                row["version_id"] = new_version_id
                row["pk"] = self.primary_key(new_version_id, str(row["target_id"]))
                copied.append(row)
            if copied:
                self._client.upsert(collection_name=self.collection_name, data=copied)
        except MilvusVectorError:
            raise
        except Exception as exc:
            raise MilvusVectorError("Milvus vector copy failed") from exc

    def dense_search(
        self,
        query_vector: list[float],
        tenant_id: str,
        asset_type: str | None,
        limit: int,
    ) -> list[VectorHit]:
        if len(query_vector) != self.config.dense_dimension:
            raise ValueError(f"Query vector dimension must be {self.config.dense_dimension}")
        if limit < 1:
            raise ValueError("Search limit must be at least 1")
        terms = [f'tenant_id == "{self._escape(tenant_id)}"']
        if asset_type:
            terms.append(f'asset_type == "{self._escape(asset_type)}"')
        try:
            results = self._client.search(
                collection_name=self.collection_name,
                data=[query_vector],
                anns_field="dense_vector",
                filter=" and ".join(terms),
                limit=limit,
                output_fields=["asset_id", "asset_type", "version_id", "target_id"],
                search_params={"metric_type": "COSINE", "params": {}},
            )
        except Exception as exc:
            raise MilvusVectorError("Milvus dense search failed") from exc
        hits: list[VectorHit] = []
        for item in results[0] if results else []:
            entity = item.get("entity", {})
            hits.append(
                VectorHit(
                    asset_id=str(entity["asset_id"]),
                    asset_type=str(entity["asset_type"]),
                    version_id=str(entity["version_id"]),
                    target_id=str(entity["target_id"]),
                    distance=float(item.get("distance", 0.0)),
                )
            )
        return hits

    def delete_version(self, version_id: str) -> None:
        try:
            self._client.delete(
                collection_name=self.collection_name,
                filter=f'version_id == "{self._escape(version_id)}"',
            )
        except Exception as exc:
            raise MilvusVectorError("Milvus version cleanup failed") from exc

    @staticmethod
    def primary_key(version_id: str, target_id: str) -> str:
        return f"{version_id}:{target_id}"

    def _query_all(self, expression: str, output_fields: list[str]) -> list[dict[str, Any]]:
        iterator = self._client.query_iterator(
            collection_name=self.collection_name,
            filter=expression,
            output_fields=output_fields,
            batch_size=256,
        )
        rows: list[dict[str, Any]] = []
        try:
            while batch := iterator.next():
                rows.extend(batch)
        finally:
            iterator.close()
        return rows

    @staticmethod
    def _escape(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"')

    @classmethod
    def _literal(cls, value: str) -> str:
        return f'"{cls._escape(value)}"'
