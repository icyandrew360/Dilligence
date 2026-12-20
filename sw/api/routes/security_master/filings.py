"""REST routes for regulatory filings and point-in-time issuer filing queries."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Query, Response, status

from sw.api.dependencies import FilingAsOfDep, ReadUoWDep, UoWDep
from sw.api.schemas.security_master.filings import (
    FilingCreateRequest,
    FilingUpdateRequest,
    FilingUpsertRequest,
    FilingUpsertResponse,
)
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models.base import NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.filing import Filing

router = APIRouter(tags=["filings"])


@router.post("/filings", response_model=Filing, status_code=status.HTTP_201_CREATED)
async def create_filing(payload: FilingCreateRequest, uow: UoWDep) -> Filing:
    return await uow.filings.create_filing(payload)


@router.put(
    "/filings/by-accession/{accession_number}",
    response_model=FilingUpsertResponse,
    responses={
        status.HTTP_201_CREATED: {
            "model": FilingUpsertResponse,
            "description": "Filing created",
        }
    },
)
async def upsert_filing_by_accession(
    accession_number: Annotated[NonEmptyStr, Path(description="Unique SEC accession number.")],
    payload: FilingUpsertRequest,
    response: Response,
    uow: UoWDep,
) -> FilingUpsertResponse:
    filing, created = await uow.filings.upsert_filing_by_accession(
        payload.to_domain(accession_number)
    )
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return FilingUpsertResponse(filing=filing, created=created)


@router.get("/filings/by-accession/{accession_number}", response_model=Filing)
async def get_filing_by_accession(
    accession_number: Annotated[NonEmptyStr, Path(description="Unique SEC accession number.")],
    uow: ReadUoWDep,
) -> Filing:
    filing = await uow.filings.get_by_accession(accession_number)
    if filing is None:
        raise EntityNotFoundError(f"Filing with accession '{accession_number}' not found")
    return filing


@router.get("/filings/{filing_id}", response_model=Filing)
async def get_filing(filing_id: UUID, uow: ReadUoWDep) -> Filing:
    filing = await uow.filings.get_filing(filing_id)
    if filing is None:
        raise EntityNotFoundError(f"Filing {filing_id} not found")
    return filing


@router.patch("/filings/{filing_id}", response_model=Filing)
async def update_filing(
    filing_id: UUID,
    payload: FilingUpdateRequest,
    uow: UoWDep,
) -> Filing:
    return await uow.filings.update_filing(filing_id, payload)


@router.get("/issuers/{issuer_id}/filings", response_model=list[Filing])
async def list_filings_by_issuer(
    issuer_id: UUID,
    as_of: FilingAsOfDep,
    uow: ReadUoWDep,
    filing_type: Annotated[
        UpperCodeStr | None,
        Query(description="Optional regulatory form type filter (e.g., 10-K, 10-Q)."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Filing]:
    if await uow.issuers.get_issuer(issuer_id) is None:
        raise EntityNotFoundError(f"Issuer {issuer_id} not found")
    return await uow.filings.list_by_issuer(
        issuer_id,
        filing_type=filing_type,
        as_of=as_of,
        limit=limit,
        offset=offset,
    )
