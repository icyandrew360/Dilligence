"""FastAPI integration tests for /api/v1/corporate-actions endpoints."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE

from .conftest import UniqueFactory


async def _seed_api_security(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
    *,
    exchange: str,
    ticker: str,
    cusip: str,
    listed_date: str = "2020-01-02",
) -> tuple[str, str, str]:
    cik = uid.cik()
    iss_resp = await client.post(
        "/api/v1/issuers/with-history",
        json={
            "history": {
                "legal_name": f"Corp {cik}",
                "cik": cik,
                "country": "US",
                "valid_from": listed_date,
            }
        },
    )
    assert iss_resp.status_code == 201
    issuer_id = iss_resp.json()["issuer"]["issuer_id"]

    inst_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={"security_type": "common_stock", "is_primary": True},
    )
    assert inst_resp.status_code == 201
    inst_id = inst_resp.json()["instrument_id"]

    cid_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "CUSIP",
            "identifier_value": cusip,
            "valid_from": listed_date,
        },
    )
    assert cid_resp.status_code == 201

    lst_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/listings/with-ticker",
        json={
            "exchange": exchange,
            "currency": "USD",
            "is_primary": True,
            "listed_date": listed_date,
            "ticker": ticker,
        },
    )
    assert lst_resp.status_code == 201
    listing_id = lst_resp.json()["listing"]["listing_id"]
    return issuer_id, inst_id, listing_id


@pytest.mark.integration
async def test_apply_corporate_action_idempotency_dry_run_and_ledger_queries(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    ex = uid.exchange("X")
    t_old = uid.ticker("OLD")
    t_new = uid.ticker("NEW")
    cusip = uid.cusip()
    _, inst_id, listing_id = await _seed_api_security(
        client, uid, exchange=ex, ticker=t_old, cusip=cusip
    )

    event_payload = {
        "action_type": "ticker_change",
        "source": "api_test",
        "external_event_id": f"api-tc-{uid.ticker('E')}",
        "effective_date": "2022-06-01",
        "listing": {"exchange": ex, "ticker": t_old},
        "new_ticker": t_new,
    }

    # 1. Dry-run does not persist
    dry_resp = await client.post(
        "/api/v1/corporate-actions/apply",
        json={"event": event_payload, "dry_run": True},
    )
    assert dry_resp.status_code == 200
    assert dry_resp.json()["dry_run"] is True
    assert dry_resp.json()["changed"] is True

    active_after_dry = await client.get(f"/api/v1/listings/{listing_id}/tickers/active")
    assert active_after_dry.status_code == 200
    assert active_after_dry.json()["ticker"] == t_old

    # 2. Live apply succeeds and writes ledger
    apply_resp = await client.post(
        "/api/v1/corporate-actions/apply",
        json={"event": event_payload},
    )
    assert apply_resp.status_code == 200
    body = apply_resp.json()
    assert body["status"] == "applied"
    assert body["changed"] is True
    event_id = body["event_id"]
    assert event_id is not None

    # 3. Re-applying exact same event returns skipped_noop
    noop_resp = await client.post(
        "/api/v1/corporate-actions/apply",
        json={"event": event_payload},
    )
    assert noop_resp.status_code == 200
    assert noop_resp.json()["status"] == "skipped_noop"
    assert noop_resp.json()["changed"] is False

    # 4. Payload drift on same (source, external_event_id) returns RFC 9457 409 Conflict
    drifted = {**event_payload, "new_ticker": uid.ticker("DRF")}
    drift_resp = await client.post(
        "/api/v1/corporate-actions/apply",
        json={"event": drifted},
    )
    assert drift_resp.status_code == 409
    assert drift_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert drift_resp.json()["code"] == "duplicate_entity"

    # 5. Ledger GET endpoints
    get_resp = await client.get(f"/api/v1/corporate-actions/events/{event_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["event_id"] == event_id
    assert len(get_resp.json()["affected_entities"]) >= 2

    list_resp = await client.get(
        "/api/v1/corporate-actions/events",
        params={"entity_type": "instrument", "entity_id": inst_id},
    )
    assert list_resp.status_code == 200
    assert list_resp.headers["x-total-count"] == "1"
    assert [e["event_id"] for e in list_resp.json()] == [event_id]

    missing_resp = await client.get(f"/api/v1/corporate-actions/events/{uuid4()}")
    assert missing_resp.status_code == 404
    assert missing_resp.json()["code"] == "entity_not_found"


@pytest.mark.integration
async def test_replay_corporate_actions_endpoint_with_merger_and_same_day_reuse(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    ex = uid.exchange("R")
    t_pred = uid.ticker("PR")
    t_succ = uid.ticker("SU")
    t_reuser = uid.ticker("RE")
    cusip_pred = uid.cusip()
    cusip_succ = uid.cusip()
    cusip_reuser = uid.cusip()

    _, pred_inst, _ = await _seed_api_security(
        client, uid, exchange=ex, ticker=t_pred, cusip=cusip_pred
    )
    _, succ_inst, _ = await _seed_api_security(
        client, uid, exchange=ex, ticker=t_succ, cusip=cusip_succ
    )
    _, reuser_inst, _ = await _seed_api_security(
        client, uid, exchange=ex, ticker=t_reuser, cusip=cusip_reuser
    )

    replay_source = f"api_replay_{uid.ticker('SRC')}"

    # Submit ticker reuse BEFORE merger in payload to verify planner intra-day ordering
    replay_resp = await client.post(
        "/api/v1/corporate-actions/replay",
        json={
            "atomic_batch": True,
            "events": [
                {
                    "action_type": "ticker_change",
                    "source": replay_source,
                    "external_event_id": f"rp-reuse-{uid.ticker('X')}",
                    "effective_date": "2023-05-01",
                    "listing": {"exchange": ex, "ticker": t_reuser},
                    "new_ticker": t_pred,
                },
                {
                    "action_type": "merger",
                    "source": replay_source,
                    "external_event_id": f"rp-mrg-{uid.ticker('M')}",
                    "effective_date": "2023-05-01",
                    "predecessor": {
                        "identifier_type": "CUSIP",
                        "identifier_value": cusip_pred,
                    },
                    "successor": {"instrument_id": succ_inst},
                    "ratio": "0.6",
                },
            ],
        },
    )
    assert replay_resp.status_code == 200
    summary = replay_resp.json()
    assert summary["status"] == "succeeded"
    assert summary["metrics"]["events_applied"] == 2
    assert summary["metrics"]["lineage_edges_created"] == 1

    # Verify PIT ticker resolution before and after 2023-05-01
    pre = await client.get(
        "/api/v1/resolve/ticker",
        params={"ticker": t_pred, "exchange": ex, "as_of": "2023-04-30"},
    )
    post = await client.get(
        "/api/v1/resolve/ticker",
        params={"ticker": t_pred, "exchange": ex, "as_of": "2023-05-01"},
    )
    assert pre.status_code == 200 and pre.json()["instrument_id"] == pred_inst
    assert post.status_code == 200 and post.json()["instrument_id"] == reuser_inst

    # Verify effective instrument lineage
    eff = await client.get(
        f"/api/v1/instruments/{pred_inst}/lineage/effective",
        params={"as_of": "2023-06-01"},
    )
    assert eff.status_code == 200
    assert eff.json()[0]["instrument_id"] == succ_inst
    assert eff.json()[0]["cumulative_ratio"] == "0.6"

    # Verify X-Total-Count header on paginated corporate-action events (including offset >= total)
    paged_events = await client.get(
        "/api/v1/corporate-actions/events",
        params={"source": replay_source, "limit": 1, "offset": 0},
    )
    assert paged_events.status_code == 200
    assert paged_events.headers["x-total-count"] == "2"
    assert len(paged_events.json()) == 1

    past_end_events = await client.get(
        "/api/v1/corporate-actions/events",
        params={"source": replay_source, "limit": 10, "offset": 5},
    )
    assert past_end_events.status_code == 200
    assert past_end_events.headers["x-total-count"] == "2"
    assert past_end_events.json() == []

    merger_only = await client.get(
        "/api/v1/corporate-actions/events",
        params={"source": replay_source, "action_type": "merger"},
    )
    assert merger_only.status_code == 200
    assert merger_only.headers["x-total-count"] == "1"
    assert len(merger_only.json()) == 1
