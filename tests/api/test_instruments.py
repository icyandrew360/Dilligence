"""End-to-end API tests for /api/v1 instruments and security_identifiers routes."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE

from .conftest import UniqueFactory

pytestmark = pytest.mark.integration


async def _create_issuer(client: httpx.AsyncClient) -> str:
    resp = await client.post("/api/v1/issuers", json={"status": "active"})
    assert resp.status_code == 201
    return resp.json()["issuer_id"]


async def _create_instrument(client: httpx.AsyncClient, issuer_id: str) -> str:
    resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={"security_type": "common_stock"},
    )
    assert resp.status_code == 201
    return resp.json()["instrument_id"]


async def test_instrument_crud_primary_conflicts_replace_primary_and_promotion(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    issuer_id = await _create_issuer(client)
    figi_a = uid.figi("A")

    inst1_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={
            "security_type": "common_stock",
            "share_class": "Class A",
            "share_class_figi": figi_a.lower(),
            "is_primary": True,
        },
    )
    assert inst1_resp.status_code == 201
    inst1 = inst1_resp.json()
    assert inst1["share_class_figi"] == figi_a
    assert inst1["is_primary"] is True

    # Duplicate is_primary=True without replace_primary -> 409 duplicate_entity
    dup_primary = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={
            "security_type": "common_stock",
            "share_class": "Class B",
            "is_primary": True,
        },
    )
    assert dup_primary.status_code == 409
    assert dup_primary.json()["code"] == "duplicate_entity"

    # Duplicate share_class_figi -> 409 duplicate_entity
    dup_figi = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={
            "security_type": "common_stock",
            "share_class": "Class C",
            "share_class_figi": figi_a,
        },
    )
    assert dup_figi.status_code == 409
    assert dup_figi.json()["code"] == "duplicate_entity"

    # replace_primary=True atomically demotes inst1 and makes inst2 primary
    inst2_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={
            "security_type": "common_stock",
            "share_class": "Class B",
            "is_primary": True,
            "replace_primary": True,
        },
    )
    assert inst2_resp.status_code == 201
    inst2_id = inst2_resp.json()["instrument_id"]
    assert inst2_resp.json()["is_primary"] is True

    refetched_inst1 = await client.get(f"/api/v1/instruments/{inst1['instrument_id']}")
    assert refetched_inst1.status_code == 200
    assert refetched_inst1.json()["is_primary"] is False

    # Promote inst1 back via set-primary
    promote_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments/{inst1['instrument_id']}/set-primary"
    )
    assert promote_resp.status_code == 200
    assert promote_resp.json()["is_primary"] is True

    # Empty {} no-op PATCH and explicit null on non-nullable field
    noop_patch = await client.patch(f"/api/v1/instruments/{inst2_id}", json={})
    assert noop_patch.status_code == 200
    assert noop_patch.json()["status"] == "active"

    null_patch = await client.patch(f"/api/v1/instruments/{inst2_id}", json={"status": None})
    assert null_patch.status_code == 422
    assert null_patch.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)

    # PATCH status & list by issuer
    patch_resp = await client.patch(
        f"/api/v1/instruments/{inst2_id}",
        json={"status": "delisted"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "delisted"

    list_resp = await client.get(f"/api/v1/issuers/{issuer_id}/instruments")
    assert list_resp.status_code == 200
    assert len(list_resp.json()) == 2

    # Missing parent returns consistent 404 on nested GET and POST
    missing_issuer = uuid4()
    assert (await client.get(f"/api/v1/issuers/{missing_issuer}/instruments")).status_code == 404
    missing_post = await client.post(
        f"/api/v1/issuers/{missing_issuer}/instruments",
        json={"security_type": "common_stock"},
    )
    assert missing_post.status_code == 404
    assert missing_post.json()["code"] == "entity_not_found"


async def test_security_identifier_lifecycle_case_insensitivity_and_figi_disambiguation(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    issuer_id = await _create_issuer(client)
    inst_id = await _create_instrument(client, issuer_id)
    isin1 = uid.isin("US")
    isin2 = uid.isin("US")
    cusip1 = uid.cusip()
    figi_c1 = uid.figi("1")
    figi_c2 = uid.figi("2")
    figi_c3 = uid.figi("3")
    figi_c4 = uid.figi("4")

    # Missing parent instrument on POST -> 404
    missing_ident = await client.post(
        f"/api/v1/instruments/{uuid4()}/identifiers",
        json={
            "identifier_type": "ISIN",
            "identifier_value": isin1,
            "valid_from": "2010-01-01",
        },
    )
    assert missing_ident.status_code == 404
    assert missing_ident.json()["code"] == "entity_not_found"

    # Add ISIN using lowercase identifier_type and identifier_value
    add_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "isin",
            "identifier_value": isin1.lower(),
            "valid_from": "2010-01-01",
        },
    )
    assert add_resp.status_code == 201
    ident = add_resp.json()
    assert ident["identifier_type"] == "ISIN"
    assert ident["identifier_value"] == isin1

    # Overlapping ISIN on same instrument -> 409 temporal_overlap
    overlap_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "ISIN",
            "identifier_value": isin1,
            "valid_from": "2015-01-01",
        },
    )
    assert overlap_resp.status_code == 409
    assert overlap_resp.json()["code"] == "temporal_overlap"

    # Transition ISIN
    trans_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers/transition",
        json={
            "identifier_type": "isin",
            "identifier_value": isin2,
            "effective_date": "2020-01-01",
            "require_active": True,
        },
    )
    assert trans_resp.status_code == 200
    assert trans_resp.json()["closed"]["valid_to"] == "2020-01-01"
    assert trans_resp.json()["opened"]["identifier_value"] == isin2

    # PIT filter with lowercase identifier_type query param
    pit_resp = await client.get(
        f"/api/v1/instruments/{inst_id}/identifiers",
        params={"identifier_type": "isin", "as_of": "2018-01-01"},
    )
    assert pit_resp.status_code == 200
    assert [r["identifier_value"] for r in pit_resp.json()] == [isin1]

    # Close active by type
    close_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers/close",
        json={"identifier_type": "ISIN", "valid_to": "2025-01-01"},
    )
    assert close_resp.status_code == 200
    assert close_resp.json()["valid_to"] == "2025-01-01"

    # require_active=True after closing fails with 409
    req_active_fail = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers/transition",
        json={
            "identifier_type": "ISIN",
            "identifier_value": uid.isin("US"),
            "effective_date": "2025-06-01",
            "require_active": True,
        },
    )
    assert req_active_fail.status_code == 409
    assert req_active_fail.json()["code"] == "temporal_validation_error"

    # Add CUSIP and close by PK
    cusip_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "CUSIP",
            "identifier_value": cusip1,
            "valid_from": "2010-01-01",
        },
    )
    assert cusip_resp.status_code == 201
    cusip = cusip_resp.json()

    close_pk = await client.post(
        f"/api/v1/security-identifiers/{cusip['identifier_id']}/close",
        json={"valid_to": "2024-06-01"},
    )
    assert close_pk.status_code == 200
    assert close_pk.json()["valid_to"] == "2024-06-01"

    # Multi-active FIGI_COMPOSITE disambiguation (previous_identifier_id and previous_value)
    fc1_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "FIGI_COMPOSITE",
            "identifier_value": figi_c1,
            "valid_from": "2015-01-01",
        },
    )
    assert fc1_resp.status_code == 201
    fc1_id = fc1_resp.json()["identifier_id"]

    fc2_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "FIGI_COMPOSITE",
            "identifier_value": figi_c2,
            "valid_from": "2016-01-01",
        },
    )
    assert fc2_resp.status_code == 201

    # Ambiguous transition without previous_identifier_id / previous_value -> 409
    amb_trans = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers/transition",
        json={
            "identifier_type": "FIGI_COMPOSITE",
            "identifier_value": figi_c3,
            "effective_date": "2020-01-01",
        },
    )
    assert amb_trans.status_code == 409
    assert amb_trans.json()["code"] == "temporal_validation_error"

    # Disambiguate using previous_identifier_id
    by_id_trans = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers/transition",
        json={
            "identifier_type": "FIGI_COMPOSITE",
            "identifier_value": figi_c3,
            "effective_date": "2020-01-01",
            "previous_identifier_id": fc1_id,
        },
    )
    assert by_id_trans.status_code == 200
    assert by_id_trans.json()["closed"]["identifier_id"] == fc1_id
    assert by_id_trans.json()["opened"]["identifier_value"] == figi_c3

    # Disambiguate using previous_value
    by_val_trans = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers/transition",
        json={
            "identifier_type": "FIGI_COMPOSITE",
            "identifier_value": figi_c4,
            "effective_date": "2021-01-01",
            "previous_value": figi_c2,
        },
    )
    assert by_val_trans.status_code == 200
    assert by_val_trans.json()["closed"]["identifier_value"] == figi_c2
    assert by_val_trans.json()["opened"]["identifier_value"] == figi_c4
