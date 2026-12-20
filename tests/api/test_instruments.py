"""End-to-end API tests for /api/v1 instruments and security_identifiers routes."""

from __future__ import annotations

from uuid import uuid4

import httpx


async def _create_issuer(client: httpx.AsyncClient) -> str:
    resp = await client.post("/api/v1/issuers", json={"status": "active"})
    assert resp.status_code == 201
    return resp.json()["issuer_id"]


async def test_instrument_crud_primary_conflicts_and_promotion(
    client: httpx.AsyncClient,
) -> None:
    issuer_id = await _create_issuer(client)

    inst1_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={
            "security_type": "common_stock",
            "share_class": "Class A",
            "share_class_figi": "bbg001s5n8v8",
            "is_primary": True,
        },
    )
    assert inst1_resp.status_code == 201
    inst1 = inst1_resp.json()
    assert inst1["share_class_figi"] == "BBG001S5N8V8"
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
            "share_class_figi": "BBG001S5N8V8",
        },
    )
    assert dup_figi.status_code == 409
    assert dup_figi.json()["code"] == "duplicate_entity"

    # Create secondary instrument, then promote via set-primary
    inst2_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={
            "security_type": "common_stock",
            "share_class": "Class C",
            "is_primary": False,
        },
    )
    assert inst2_resp.status_code == 201
    inst2_id = inst2_resp.json()["instrument_id"]

    promote_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments/{inst2_id}/set-primary"
    )
    assert promote_resp.status_code == 200
    assert promote_resp.json()["is_primary"] is True

    # Original primary was atomically demoted
    refetched_inst1 = await client.get(f"/api/v1/instruments/{inst1['instrument_id']}")
    assert refetched_inst1.status_code == 200
    assert refetched_inst1.json()["is_primary"] is False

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

    # Missing issuer returns 404 on nested GET
    assert (await client.get(f"/api/v1/issuers/{uuid4()}/instruments")).status_code == 404


async def test_security_identifier_lifecycle_and_overlap_conflict(
    client: httpx.AsyncClient,
) -> None:
    issuer_id = await _create_issuer(client)
    inst_id = (
        await client.post(
            f"/api/v1/issuers/{issuer_id}/instruments",
            json={"security_type": "common_stock"},
        )
    ).json()["instrument_id"]

    # Add ISIN
    add_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "ISIN",
            "identifier_value": "us0378331005",
            "valid_from": "2010-01-01",
        },
    )
    assert add_resp.status_code == 201
    ident = add_resp.json()
    assert ident["identifier_value"] == "US0378331005"

    # Overlapping ISIN on same instrument -> 409 temporal_overlap
    overlap_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "ISIN",
            "identifier_value": "US0378331005",
            "valid_from": "2015-01-01",
        },
    )
    assert overlap_resp.status_code == 409
    assert overlap_resp.json()["code"] == "temporal_overlap"

    # Transition ISIN
    trans_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers/transition",
        json={
            "identifier_type": "ISIN",
            "identifier_value": "US9999999999",
            "effective_date": "2020-01-01",
        },
    )
    assert trans_resp.status_code == 200
    assert trans_resp.json()["closed"]["valid_to"] == "2020-01-01"
    assert trans_resp.json()["opened"]["identifier_value"] == "US9999999999"

    # PIT filter
    pit_resp = await client.get(
        f"/api/v1/instruments/{inst_id}/identifiers",
        params={"identifier_type": "ISIN", "as_of": "2018-01-01"},
    )
    assert pit_resp.status_code == 200
    assert [r["identifier_value"] for r in pit_resp.json()] == ["US0378331005"]

    # Close active by type
    close_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers/close",
        json={"identifier_type": "ISIN", "valid_to": "2025-01-01"},
    )
    assert close_resp.status_code == 200
    assert close_resp.json()["valid_to"] == "2025-01-01"

    # Add CUSIP and close by PK
    cusip = (
        await client.post(
            f"/api/v1/instruments/{inst_id}/identifiers",
            json={
                "identifier_type": "CUSIP",
                "identifier_value": "037833100",
                "valid_from": "2010-01-01",
            },
        )
    ).json()
    close_pk = await client.post(
        f"/api/v1/security-identifiers/{cusip['identifier_id']}/close",
        json={"valid_to": "2024-06-01"},
    )
    assert close_pk.status_code == 200
    assert close_pk.json()["valid_to"] == "2024-06-01"
