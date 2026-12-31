"""Security Master entity curation application service (zero SQL / zero psycopg)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Self
from uuid import UUID

from sw.core.database.postgres import PostgresClient
from sw.security_master.application.dto import IssuerSummary, IssuerSummaryPage
from sw.security_master.domain.enums import (
    DelistingReason,
    IssuerStatus,
    ListingIdentifierType,
    SecurityIdentifierType,
)
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models.base import TemporalTransitionResult
from sw.security_master.domain.models.filing import Filing, FilingCreate, FilingUpdate
from sw.security_master.domain.models.identifier import (
    ListingIdentifier,
    ListingIdentifierCreate,
    ListingIdentifierTransition,
    SecurityIdentifier,
    SecurityIdentifierCreate,
    SecurityIdentifierTransition,
)
from sw.security_master.domain.models.instrument import (
    Instrument,
    InstrumentCreate,
    InstrumentUpdate,
)
from sw.security_master.domain.models.issuer import (
    Issuer,
    IssuerCreate,
    IssuerHistory,
    IssuerHistoryCreate,
    IssuerHistoryInput,
    IssuerHistoryTransition,
    IssuerUpdate,
)
from sw.security_master.domain.models.lineage import (
    InstrumentLineage,
    InstrumentLineageCreate,
    InstrumentLineageUpdate,
)
from sw.security_master.domain.models.listing import (
    Listing,
    ListingCreate,
    ListingTicker,
    ListingTickerCreate,
    ListingTickerTransition,
    ListingUpdate,
)
from sw.security_master.persistence.unit_of_work import (
    SecurityMasterUnitOfWork,
    open_read_uow,
    open_write_uow,
)


class SecurityMasterCurationService:
    """Application-layer CRUD & lifecycle curation service for Security Master entities.

    Centralizes transaction scoping (read-only repeatable-read snapshots for GETs, atomic
    read-write transactions for mutations) and parent-existence validation so HTTP/CLI
    delivery layers never talk directly to persistence repositories or UnitOfWork.
    """

    def __init__(
        self,
        postgres: PostgresClient | None = None,
        *,
        uow: SecurityMasterUnitOfWork | None = None,
        conn: Any | None = None,
        timeout: float = 5.0,
        statement_timeout_ms: int | None = None,
    ) -> None:
        if sum(x is not None for x in (postgres, uow, conn)) != 1:
            raise ValueError("Provide exactly one of 'postgres', 'uow', or 'conn'")
        self._postgres = postgres
        self._external_uow = uow
        self._external_conn = conn
        self._timeout = timeout
        self._statement_timeout_ms = statement_timeout_ms

    @classmethod
    def from_uow(cls, uow: SecurityMasterUnitOfWork) -> Self:
        """Bind the service to an active SecurityMasterUnitOfWork."""
        return cls(uow=uow)

    @classmethod
    def from_connection(cls, conn: Any) -> Self:
        """Bind the service to an existing caller-managed database connection."""
        return cls(conn=conn)

    def _read_uow(self, *, repeatable_read: bool = True) -> Any:
        return open_read_uow(
            postgres=self._postgres,
            uow=self._external_uow,
            conn=self._external_conn,
            timeout=self._timeout,
            repeatable_read=repeatable_read,
            statement_timeout_ms=self._statement_timeout_ms,
        )

    def _write_uow(self) -> Any:
        return open_write_uow(
            postgres=self._postgres,
            uow=self._external_uow,
            conn=self._external_conn,
            timeout=self._timeout,
            statement_timeout_ms=self._statement_timeout_ms,
        )

    # ------------------------------------------------------------------
    # Shared parent-existence guards
    # ------------------------------------------------------------------

    @staticmethod
    async def _require_issuer(uow: SecurityMasterUnitOfWork, issuer_id: UUID) -> Issuer:
        issuer = await uow.issuers.get_issuer(issuer_id)
        if issuer is None:
            raise EntityNotFoundError(f"Issuer {issuer_id} not found")
        return issuer

    @staticmethod
    async def _require_instrument(
        uow: SecurityMasterUnitOfWork,
        instrument_id: UUID,
    ) -> Instrument:
        instrument = await uow.instruments.get_instrument(instrument_id)
        if instrument is None:
            raise EntityNotFoundError(f"Instrument {instrument_id} not found")
        return instrument

    @staticmethod
    async def _require_listing(uow: SecurityMasterUnitOfWork, listing_id: UUID) -> Listing:
        listing = await uow.listings.get_listing(listing_id)
        if listing is None:
            raise EntityNotFoundError(f"Listing {listing_id} not found")
        return listing

    # ------------------------------------------------------------------
    # Issuers & issuer_history
    # ------------------------------------------------------------------

    async def list_issuers(
        self,
        *,
        status: IssuerStatus | None = None,
        country: str | None = None,
        search: str | None = None,
        as_of: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Issuer]:
        async with self._read_uow() as uow:
            return await uow.issuers.list_issuers(
                status=status,
                country=country,
                search=search,
                as_of=as_of,
                limit=limit,
                offset=offset,
            )

    async def list_issuers_with_total(
        self,
        *,
        status: IssuerStatus | None = None,
        country: str | None = None,
        search: str | None = None,
        as_of: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[Issuer], int]:
        """List issuers paired with a snapshot-consistent total count."""
        async with self._read_uow(repeatable_read=True) as uow:
            items = await uow.issuers.list_issuers(
                status=status,
                country=country,
                search=search,
                as_of=as_of,
                limit=limit,
                offset=offset,
            )
            total = await uow.issuers.count_issuers(
                status=status,
                country=country,
                search=search,
                as_of=as_of,
            )
            return items, total

    async def list_issuer_summaries(
        self,
        *,
        status: IssuerStatus | None = None,
        country: str | None = None,
        search: str | None = None,
        as_of: date | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> IssuerSummaryPage:
        """List paginated issuer directory summaries with active/PIT history and instrument counts."""
        async with self._read_uow(repeatable_read=True) as uow:
            rows = await uow.issuers.list_issuer_summaries(
                status=status,
                country=country,
                search=search,
                as_of=as_of,
                limit=limit,
                offset=offset,
            )
            total = await uow.issuers.count_issuers(
                status=status,
                country=country,
                search=search,
                as_of=as_of,
            )
            return IssuerSummaryPage(
                items=tuple(IssuerSummary.model_validate(row) for row in rows),
                total=total,
                limit=limit,
                offset=offset,
            )

    async def create_issuer(self, data: IssuerCreate | None = None) -> Issuer:
        async with self._write_uow() as uow:
            return await uow.issuers.create_issuer(data)

    async def create_issuer_with_history(
        self,
        history: IssuerHistoryInput,
        *,
        issuer: IssuerCreate | None = None,
    ) -> tuple[Issuer, IssuerHistory]:
        async with self._write_uow() as uow:
            return await uow.issuers.create_issuer_with_history(history, issuer=issuer)

    async def get_issuer(self, issuer_id: UUID) -> Issuer:
        async with self._read_uow() as uow:
            return await self._require_issuer(uow, issuer_id)

    async def update_issuer(self, issuer_id: UUID, data: IssuerUpdate) -> Issuer:
        async with self._write_uow() as uow:
            return await uow.issuers.update_issuer(issuer_id, data)

    async def list_issuer_history(
        self,
        issuer_id: UUID,
        *,
        as_of: date | None = None,
    ) -> list[IssuerHistory]:
        async with self._read_uow() as uow:
            await self._require_issuer(uow, issuer_id)
            return await uow.issuers.list_issuer_history(issuer_id, as_of=as_of)

    async def get_active_issuer_history(self, issuer_id: UUID) -> IssuerHistory:
        async with self._read_uow() as uow:
            await self._require_issuer(uow, issuer_id)
            active = await uow.issuers.get_active_issuer_history(issuer_id)
            if active is None:
                raise EntityNotFoundError(
                    f"No active issuer_history found for issuer {issuer_id}"
                )
            return active

    async def add_issuer_history(self, data: IssuerHistoryCreate) -> IssuerHistory:
        async with self._write_uow() as uow:
            await self._require_issuer(uow, data.issuer_id)
            return await uow.issuers.add_issuer_history(data)

    async def transition_issuer_history(
        self,
        issuer_id: UUID,
        data: IssuerHistoryTransition,
        *,
        require_active: bool = False,
    ) -> TemporalTransitionResult[IssuerHistory]:
        async with self._write_uow() as uow:
            return await uow.issuers.transition_issuer_history(
                issuer_id,
                data,
                require_active=require_active,
            )

    async def close_active_issuer_history(
        self,
        issuer_id: UUID,
        valid_to: date,
    ) -> IssuerHistory:
        async with self._write_uow() as uow:
            return await uow.issuers.close_active_issuer_history(issuer_id, valid_to)

    # ------------------------------------------------------------------
    # Instruments & security_identifiers
    # ------------------------------------------------------------------

    async def create_instrument(
        self,
        data: InstrumentCreate,
        *,
        replace_primary: bool = False,
    ) -> Instrument:
        async with self._write_uow() as uow:
            await self._require_issuer(uow, data.issuer_id)
            return await uow.instruments.create_instrument(
                data,
                replace_primary=replace_primary,
            )

    async def list_instruments_by_issuer(self, issuer_id: UUID) -> list[Instrument]:
        async with self._read_uow() as uow:
            await self._require_issuer(uow, issuer_id)
            return await uow.instruments.list_by_issuer(issuer_id)

    async def get_instrument(self, instrument_id: UUID) -> Instrument:
        async with self._read_uow() as uow:
            return await self._require_instrument(uow, instrument_id)

    async def update_instrument(
        self,
        instrument_id: UUID,
        data: InstrumentUpdate,
    ) -> Instrument:
        async with self._write_uow() as uow:
            return await uow.instruments.update_instrument(instrument_id, data)

    async def set_primary_instrument(
        self,
        issuer_id: UUID,
        instrument_id: UUID,
    ) -> Instrument:
        async with self._write_uow() as uow:
            return await uow.instruments.set_primary_instrument(issuer_id, instrument_id)

    async def list_security_identifiers(
        self,
        instrument_id: UUID,
        *,
        identifier_type: SecurityIdentifierType | None = None,
        as_of: date | None = None,
    ) -> list[SecurityIdentifier]:
        async with self._read_uow() as uow:
            await self._require_instrument(uow, instrument_id)
            return await uow.security_identifiers.list_security_identifiers(
                instrument_id,
                identifier_type=identifier_type,
                as_of=as_of,
            )

    async def add_security_identifier(
        self,
        data: SecurityIdentifierCreate,
    ) -> SecurityIdentifier:
        async with self._write_uow() as uow:
            await self._require_instrument(uow, data.instrument_id)
            return await uow.security_identifiers.add_security_identifier(data)

    async def transition_security_identifier(
        self,
        instrument_id: UUID,
        data: SecurityIdentifierTransition,
        *,
        require_active: bool = False,
    ) -> TemporalTransitionResult[SecurityIdentifier]:
        async with self._write_uow() as uow:
            return await uow.security_identifiers.transition_security_identifier(
                instrument_id,
                data,
                require_active=require_active,
            )

    async def close_active_security_identifier(
        self,
        instrument_id: UUID,
        identifier_type: SecurityIdentifierType,
        valid_to: date,
        *,
        identifier_value: str | None = None,
    ) -> SecurityIdentifier:
        async with self._write_uow() as uow:
            return await uow.security_identifiers.close_active_security_identifier(
                instrument_id,
                identifier_type,
                valid_to,
                identifier_value=identifier_value,
            )

    async def close_security_identifier(
        self,
        identifier_id: UUID,
        valid_to: date,
    ) -> SecurityIdentifier:
        async with self._write_uow() as uow:
            return await uow.security_identifiers.close_security_identifier(
                identifier_id,
                valid_to,
            )

    # ------------------------------------------------------------------
    # Listings, tickers & listing_identifiers
    # ------------------------------------------------------------------

    async def create_listing(
        self,
        data: ListingCreate,
        *,
        replace_primary: bool = False,
    ) -> Listing:
        async with self._write_uow() as uow:
            await self._require_instrument(uow, data.instrument_id)
            return await uow.listings.create_listing(data, replace_primary=replace_primary)

    async def create_listing_with_ticker(
        self,
        listing: ListingCreate,
        ticker: str,
        *,
        valid_from: date | None = None,
        valid_to: date | None = None,
        replace_primary: bool = False,
    ) -> tuple[Listing, ListingTicker]:
        async with self._write_uow() as uow:
            await self._require_instrument(uow, listing.instrument_id)
            return await uow.listings.create_listing_with_ticker(
                listing,
                ticker,
                valid_from=valid_from,
                valid_to=valid_to,
                replace_primary=replace_primary,
            )

    async def list_listings_by_instrument(self, instrument_id: UUID) -> list[Listing]:
        async with self._read_uow() as uow:
            await self._require_instrument(uow, instrument_id)
            return await uow.listings.list_by_instrument(instrument_id)

    async def get_listing(self, listing_id: UUID) -> Listing:
        async with self._read_uow() as uow:
            return await self._require_listing(uow, listing_id)

    async def update_listing(self, listing_id: UUID, data: ListingUpdate) -> Listing:
        async with self._write_uow() as uow:
            return await uow.listings.update_listing(listing_id, data)

    async def set_primary_listing(
        self,
        instrument_id: UUID,
        listing_id: UUID,
    ) -> Listing:
        async with self._write_uow() as uow:
            return await uow.listings.set_primary_listing(instrument_id, listing_id)

    async def delist_listing(
        self,
        listing_id: UUID,
        delisted_date: date,
        reason: DelistingReason | None = None,
        *,
        close_active_tickers: bool = True,
        close_active_identifiers: bool = True,
    ) -> Listing:
        async with self._write_uow() as uow:
            return await uow.listings.delist_listing(
                listing_id,
                delisted_date,
                reason,
                close_active_tickers=close_active_tickers,
                close_active_identifiers=close_active_identifiers,
            )

    async def list_listing_tickers(
        self,
        listing_id: UUID,
        *,
        as_of: date | None = None,
    ) -> list[ListingTicker]:
        async with self._read_uow() as uow:
            await self._require_listing(uow, listing_id)
            return await uow.listings.list_tickers(listing_id, as_of=as_of)

    async def get_active_listing_ticker(self, listing_id: UUID) -> ListingTicker:
        async with self._read_uow() as uow:
            await self._require_listing(uow, listing_id)
            active = await uow.listings.get_active_ticker(listing_id)
            if active is None:
                raise EntityNotFoundError(
                    f"No active listing_ticker found for listing {listing_id}"
                )
            return active

    async def add_listing_ticker(self, data: ListingTickerCreate) -> ListingTicker:
        async with self._write_uow() as uow:
            return await uow.listings.add_listing_ticker(data)

    async def transition_listing_ticker(
        self,
        listing_id: UUID,
        data: ListingTickerTransition,
        *,
        require_active: bool = False,
    ) -> TemporalTransitionResult[ListingTicker]:
        async with self._write_uow() as uow:
            return await uow.listings.transition_listing_ticker(
                listing_id,
                data,
                require_active=require_active,
            )

    async def close_active_listing_ticker(
        self,
        listing_id: UUID,
        valid_to: date,
    ) -> ListingTicker:
        async with self._write_uow() as uow:
            return await uow.listings.close_active_listing_ticker(listing_id, valid_to)

    async def list_listing_identifiers(
        self,
        listing_id: UUID,
        *,
        identifier_type: ListingIdentifierType | None = None,
        as_of: date | None = None,
    ) -> list[ListingIdentifier]:
        async with self._read_uow() as uow:
            await self._require_listing(uow, listing_id)
            return await uow.listing_identifiers.list_listing_identifiers(
                listing_id,
                identifier_type=identifier_type,
                as_of=as_of,
            )

    async def add_listing_identifier(
        self,
        data: ListingIdentifierCreate,
    ) -> ListingIdentifier:
        async with self._write_uow() as uow:
            await self._require_listing(uow, data.listing_id)
            return await uow.listing_identifiers.add_listing_identifier(data)

    async def transition_listing_identifier(
        self,
        listing_id: UUID,
        data: ListingIdentifierTransition,
        *,
        require_active: bool = False,
    ) -> TemporalTransitionResult[ListingIdentifier]:
        async with self._write_uow() as uow:
            return await uow.listing_identifiers.transition_listing_identifier(
                listing_id,
                data,
                require_active=require_active,
            )

    async def close_active_listing_identifier(
        self,
        listing_id: UUID,
        identifier_type: ListingIdentifierType,
        valid_to: date,
    ) -> ListingIdentifier:
        async with self._write_uow() as uow:
            return await uow.listing_identifiers.close_active_listing_identifier(
                listing_id,
                identifier_type,
                valid_to,
            )

    async def close_listing_identifier(
        self,
        listing_identifier_id: UUID,
        valid_to: date,
    ) -> ListingIdentifier:
        async with self._write_uow() as uow:
            return await uow.listing_identifiers.close_listing_identifier(
                listing_identifier_id,
                valid_to,
            )

    # ------------------------------------------------------------------
    # Filings
    # ------------------------------------------------------------------

    async def create_filing(self, data: FilingCreate) -> Filing:
        async with self._write_uow() as uow:
            return await uow.filings.create_filing(data)

    async def upsert_filing_by_accession(
        self,
        data: FilingCreate,
    ) -> tuple[Filing, bool]:
        async with self._write_uow() as uow:
            return await uow.filings.upsert_filing_by_accession(data)

    async def get_filing_by_accession(self, accession_number: str) -> Filing:
        async with self._read_uow() as uow:
            filing = await uow.filings.get_by_accession(accession_number)
            if filing is None:
                raise EntityNotFoundError(
                    f"Filing with accession '{accession_number}' not found"
                )
            return filing

    async def get_filing(self, filing_id: UUID) -> Filing:
        async with self._read_uow() as uow:
            filing = await uow.filings.get_filing(filing_id)
            if filing is None:
                raise EntityNotFoundError(f"Filing {filing_id} not found")
            return filing

    async def update_filing(self, filing_id: UUID, data: FilingUpdate) -> Filing:
        async with self._write_uow() as uow:
            return await uow.filings.update_filing(filing_id, data)

    async def list_filings_by_issuer(
        self,
        issuer_id: UUID,
        *,
        filing_type: str | None = None,
        as_of: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[Filing]:
        async with self._read_uow() as uow:
            await self._require_issuer(uow, issuer_id)
            return await uow.filings.list_by_issuer(
                issuer_id,
                filing_type=filing_type,
                as_of=as_of,
                limit=limit,
                offset=offset,
            )

    async def list_filings_by_issuer_with_total(
        self,
        issuer_id: UUID,
        *,
        filing_type: str | None = None,
        as_of: datetime | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[Filing], int]:
        """List filings for an issuer paired with a snapshot-consistent total count."""
        async with self._read_uow(repeatable_read=True) as uow:
            await self._require_issuer(uow, issuer_id)
            items = await uow.filings.list_by_issuer(
                issuer_id,
                filing_type=filing_type,
                as_of=as_of,
                limit=limit,
                offset=offset,
            )
            total = await uow.filings.count_filings_by_issuer(
                issuer_id,
                filing_type=filing_type,
                as_of=as_of,
            )
            return items, total

    # ------------------------------------------------------------------
    # Lineage edge CRUD & single-hop lookups
    # ------------------------------------------------------------------

    async def create_lineage_edge(
        self,
        data: InstrumentLineageCreate,
    ) -> InstrumentLineage:
        async with self._write_uow() as uow:
            return await uow.lineage.create_lineage_edge(data)

    async def get_lineage_edge(self, lineage_id: UUID) -> InstrumentLineage:
        async with self._read_uow() as uow:
            edge = await uow.lineage.get_lineage_edge(lineage_id)
            if edge is None:
                raise EntityNotFoundError(f"InstrumentLineage {lineage_id} not found")
            return edge

    async def update_lineage_edge(
        self,
        lineage_id: UUID,
        data: InstrumentLineageUpdate,
    ) -> InstrumentLineage:
        async with self._write_uow() as uow:
            return await uow.lineage.update_lineage_edge(lineage_id, data)

    async def list_lineage_successors(
        self,
        instrument_id: UUID,
        *,
        as_of: date | None = None,
    ) -> list[InstrumentLineage]:
        async with self._read_uow() as uow:
            await self._require_instrument(uow, instrument_id)
            return await uow.lineage.list_successors(instrument_id, as_of=as_of)

    async def list_lineage_predecessors(
        self,
        instrument_id: UUID,
        *,
        as_of: date | None = None,
    ) -> list[InstrumentLineage]:
        async with self._read_uow() as uow:
            await self._require_instrument(uow, instrument_id)
            return await uow.lineage.list_predecessors(instrument_id, as_of=as_of)
