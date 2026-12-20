"""End-to-end API tests for /api/v1 lineage edge CRUD and graph/path/effective routes."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE

pytestmark = pytest.mark.integration


async def _create_instrument(client: httpx.AsyncClient, name: str) -> str:
    bundle_resp = await client.post(
        "/api/v1/issuers/with-history",
        json={"history": {"legal_name": name, "valid_from": "2010-01-01"}},
    )
    assert bundle_resp.status_code == 201
    issuer_id = bundle_resp.json()["issuer"]["issuer_id"]

    inst_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={"security_type": "common_stock", "is_primary": True},
    )
    assert inst_resp.status_code == 201
    return inst_resp.json()["instrument_id"]


async def test_lineage_crud_graph_paths_and_effective_outcomes(
    client: httpx.AsyncClient,
) -> None:
    parent_id = await _create_instrument(client, "Parent Corp")
    spinoff_id = await _create_instrument(client, "Spinoff Co")
    acquirer_id = await _create_instrument(client, "Acquirer Corp")

    # Self-edge rejected by Pydantic -> 422 ProblemDetail
    self_edge = await client.post(
        "/api/v1/lineage",
        json={
            "predecessor_instrument_id": parent_id,
            "successor_instrument_id": parent_id,
            "event_type": "merger",
            "effective_date": "2020-01-01",
        },
    )
    assert self_edge.status_code == 422
    assert self_edge.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)

    # Body-referenced missing FK stays 409 foreign_key_violation
    missing_fk = await client.post(
        "/api/v1/lineage",
        json={
            "predecessor_instrument_id": str(uuid4()),
            "successor_instrument_id": acquirer_id,
            "event_type": "merger",
            "effective_date": "2020-01-01",
        },
    )
    assert missing_fk.status_code == 409
    assert missing_fk.json()["code"] == "foreign_key_violation"

    # Create spinoff edge (non-terminating)
    spin_resp = await client.post(
        "/api/v1/lineage",
        json={
            "predecessor_instrument_id": parent_id,
            "successor_instrument_id": spinoff_id,
            "event_type": "spinoff",
            "effective_date": "2020-06-01",
            "ratio": "0.25",
            "notes": "1-for-4 spinoff",
        },
    )
    assert spin_resp.status_code == 201
    spin_edge = spin_resp.json()
    assert spin_edge["ratio"] == "0.25"

    # Fetch and PATCH edge notes
    get_resp = await client.get(f"/api/v1/lineage/{spin_edge['lineage_id']}")
    assert get_resp.status_code == 200

    patch_resp = await client.patch(
        f"/api/v1/lineage/{spin_edge['lineage_id']}",
        json={"notes": "Updated spinoff note"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["notes"] == "Updated spinoff note"

    # Subsequent merger edge (terminates parent into acquirer)
    merger_resp = await client.post(
        "/api/v1/lineage",
        json={
            "predecessor_instrument_id": parent_id,
            "successor_instrument_id": acquirer_id,
            "event_type": "merger",
            "effective_date": "2022-03-15",
            "ratio": "1.5",
        },
    )
    assert merger_resp.status_code == 201

    # Single-hop successors & predecessors with PIT cutoff
    succ_2021 = await client.get(
        f"/api/v1/instruments/{parent_id}/lineage/successors",
        params={"as_of": "2021-01-01"},
    )
    assert succ_2021.status_code == 200
    assert len(succ_2021.json()) == 1
    assert succ_2021.json()[0]["event_type"] == "spinoff"

    preds = await client.get(f"/api/v1/instruments/{acquirer_id}/lineage/predecessors")
    assert preds.status_code == 200
    assert len(preds.json()) == 1
    assert preds.json()[0]["predecessor_instrument_id"] == parent_id

    # Multi-hop graph traversal
    graph = await client.get(
        f"/api/v1/instruments/{parent_id}/lineage/graph",
        params={"direction": "forward", "as_of": "2023-01-01"},
    )
    assert graph.status_code == 200
    graph_body = graph.json()
    assert len(graph_body["edges"]) == 2
    assert set(graph_body["nodes"].keys()) == {parent_id, spinoff_id, acquirer_id}

    # Paths endpoint rejects direction=both at FastAPI boundary -> 422 ProblemDetail with errors
    bad_dir = await client.get(
        f"/api/v1/instruments/{parent_id}/lineage/paths",
        params={"direction": "both"},
    )
    assert bad_dir.status_code == 422
    assert bad_dir.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert bad_dir.json()["code"] == "validation_error"
    assert bad_dir.json()["errors"]

    paths = await client.get(
        f"/api/v1/instruments/{parent_id}/lineage/paths",
        params={"direction": "forward", "as_of": "2023-01-01"},
    )
    assert paths.status_code == 200
    assert len(paths.json()) == 2

    # Effective economic holdings on 2023-01-01: acquirer (1.5) + spinoff (0.25)
    effective = await client.get(
        f"/api/v1/instruments/{parent_id}/lineage/effective",
        params={"as_of": "2023-01-01", "include_spinoffs": "true"},
    )
    assert effective.status_code == 200
    outcomes = {row["instrument_id"]: row["cumulative_ratio"] for row in effective.json()}
    assert outcomes == {acquirer_id: "1.5", spinoff_id: "0.25"}

    # Missing instrument -> 404; invalid date bounds -> 422
    assert (await client.get(f"/api/v1/instruments/{uuid4()}/lineage/graph")).status_code == 404
    bad_dates = await client.get(
        f"/api/v1/instruments/{parent_id}/lineage/graph",
        params={"from_date": "2024-01-01", "as_of": "2023-01-01"},
    )
    assert bad_dates.status_code == 422
    assert bad_dates.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
