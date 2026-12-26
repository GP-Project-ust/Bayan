"""منسّق الفهرسة التزايدية والحتمية للبيانات الوصفية في pgvector."""

from __future__ import annotations

from typing import Any, Mapping

from app.services.onboarding.discovery.models import DiscoveryReport

from .builder import SemanticEntryBuilder
from .embedder import OfficialEmbeddingService
from .models import IndexedRecord, IndexingSummary, SemanticEntry
from .repository import SemanticIndexRepository


class SemanticIndexer:
    """فهرسة تزايدية idempotent تحافظ على الحالة السليمة عند الأعطال الجزئية."""

    def __init__(
        self,
        *,
        repository: SemanticIndexRepository,
        embedder: OfficialEmbeddingService | None = None,
        builder: SemanticEntryBuilder | None = None,
    ):
        self.repository = repository
        self.embedder = embedder or OfficialEmbeddingService()
        self.builder = builder or SemanticEntryBuilder()

    def index_report(
        self,
        report: DiscoveryReport,
        *,
        tenant_id: str,
        source_id: str,
        approved_semantics: Mapping[str, Mapping[str, Any]] | None = None,
        table_card_mode: bool = False,
        active_tables_only: bool = False,
        purge_retired: bool = False,
    ) -> IndexingSummary:
        """بناء وتضمين وحفظ الفهرس الدلالي للمصدر بشكل تزايدي آمن."""
        self.repository.ensure_schema()

        config_id = self.embedder.config_id
        entries = self.builder.build_from_report(
            report,
            tenant_id=tenant_id,
            source_id=source_id,
            embedding_config_id=config_id,
            approved_semantics=approved_semantics,
            table_card_mode=table_card_mode,
            active_tables_only=active_tables_only,
        )
        existing = self.repository.fetch_existing_states(
            tenant_id=tenant_id,
            source_id=source_id,
        )

        inserted = 0
        updated = 0
        unchanged = 0
        to_embed: list[SemanticEntry] = []

        for entry in entries:
            prev = existing.get(entry.entry_id)
            if prev is None:
                inserted += 1
                to_embed.append(entry)
            elif (
                prev.content_hash == entry.content_hash
                and prev.embedding_config_id == config_id
                and prev.indexing_state == "indexed"
            ):
                unchanged += 1
            else:
                updated += 1
                to_embed.append(entry)

        # كتابة تدريجية قابلة للاستئناف: كل دفعة تُضمَّن وتُحفظ فوراً بمعاملتها
        # الخاصة — فإذا قُطعت الفهرسة (مهلة سحابية أو حد معدل) تُكمل إعادة
        # المحاولة من حيث توقفت بدل إعادة تضمين كل شيء من الصفر.
        write_chunk = 128
        upserts_count = 0
        for start in range(0, len(to_embed), write_chunk):
            chunk = to_embed[start : start + write_chunk]
            chunk_vectors = self.embedder.embed_texts(
                [e.searchable_text for e in chunk]
            )
            chunk_upserts = [
                IndexedRecord(entry=entry, embedding=vec)
                for entry, vec in zip(chunk, chunk_vectors, strict=True)
            ]
            self.repository.apply_changes(
                tenant_id=tenant_id,
                source_id=source_id,
                upserts=chunk_upserts,
                retire_ids=[],
            )
            upserts_count += len(chunk_upserts)

        current_ids = {entry.entry_id for entry in entries}
        retire_ids = sorted(
            entry_id
            for entry_id, state in existing.items()
            if state.indexing_state == "indexed" and entry_id not in current_ids
        )
        if retire_ids or upserts_count == 0:
            self.repository.apply_changes(
                tenant_id=tenant_id,
                source_id=source_id,
                upserts=[],
                retire_ids=retire_ids,
            )
        if purge_retired and hasattr(self.repository, "purge_retired"):
            self.repository.purge_retired(tenant_id=tenant_id, source_id=source_id)

        return IndexingSummary(
            tenant_id=tenant_id,
            source_id=source_id,
            catalog_version=self.builder.catalog_version,
            rules_version=report.rules_version,
            embedding_config_id=config_id,
            catalog_fingerprint=report.catalog_fingerprint,
            structural_fingerprint=report.structural_fingerprint,
            inserted=inserted,
            updated=updated,
            unchanged=unchanged,
            retired=len(retire_ids),
            embedded_count=len(to_embed),
            reused_vectors=unchanged,
            total_active=len(entries),
        )
