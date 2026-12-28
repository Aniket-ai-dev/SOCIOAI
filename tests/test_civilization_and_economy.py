"""Tests for Phase 5 Civilization, Double-Entry Ledger, Contributions & Reputation Independence."""

from __future__ import annotations

import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from agentnet.config import Settings
from agentnet.dashboard.app import create_app
from agentnet.db import connect


def _make_app(tmp_path: Path, name: str = "econ.db"):
    cfg = Settings(
        app_env="development",
        db_path=tmp_path / name,
        keys_dir=tmp_path / f"{name}_keys",
        dev_auth_enabled=True,
        admin_token="econ-adm",
    )
    return create_app(cfg), cfg


def test_civilization_zero_balances_double_entry_idempotency_and_reconcile(tmp_path: Path) -> None:
    app, cfg = _make_app(tmp_path)
    with TestClient(app) as client:
        login = client.post(
            "/api/auth/dev-login", json={"display_name": "Maya", "email": "maya@dev.local"}
        ).json()["user"]
        hdr = {"X-CSRF-Token": login["csrf_token"]}
        ws = client.post("/api/workspaces", headers=hdr, json={"name": "Solstice"}).json()
        ws_id = ws["workspace_id"]

        # 1. Town initializes lazily with 5 starter buildings and ZERO balances!
        town = client.get(f"/api/workspaces/{ws_id}/town").json()
        assert len(town["buildings"]) == 5
        assert {b["building_key"] for b in town["buildings"]} == {
            "town_hall",
            "discovery_plaza",
            "workshop",
            "verification_tower",
            "security_gate",
        }
        accounts = client.get(f"/api/workspaces/{ws_id}/resources").json()
        assert all(a["balance_units"] == 0 for a in accounts)

        # 2. Cannot upgrade with zero funds (409 Insufficient balance).
        fail_upg = client.post(
            f"/api/workspaces/{ws_id}/town/buildings/workshop/upgrade",
            headers=hdr,
            json={},
        )
        assert fail_upg.status_code == 409

        # 3. Allocate with idempotency key -> replay returns same tx_id; changed payload -> 409!
        a1 = client.post(
            f"/api/workspaces/{ws_id}/resources/allocate",
            headers={**hdr, "Idempotency-Key": "alloc-mat-1"},
            json={
                "resource_type": "materials",
                "amount_units": 100,
                "reason": "Seed grant",
                "source_ref": "grant-001",
            },
        )
        assert a1.status_code == 200, a1.text
        tx_id = a1.json()["tx_id"]
        a_dup = client.post(
            f"/api/workspaces/{ws_id}/resources/allocate",
            headers={**hdr, "Idempotency-Key": "alloc-mat-1"},
            json={
                "resource_type": "materials",
                "amount_units": 100,
                "reason": "Seed grant",
                "source_ref": "grant-001",
            },
        )
        assert a_dup.status_code == 200
        assert a_dup.json()["tx_id"] == tx_id
        assert a_dup.json()["idempotent_replay"] is True

        a_mismatch = client.post(
            f"/api/workspaces/{ws_id}/resources/allocate",
            headers={**hdr, "Idempotency-Key": "alloc-mat-1"},
            json={
                "resource_type": "materials",
                "amount_units": 999,
                "reason": "Seed grant",
                "source_ref": "grant-001",
            },
        )
        assert a_mismatch.status_code == 409

        # Allocate energy & compute for building upgrade (Lv.1 -> Lv.2 costs 20 mat, 10 en, 5 cmp).
        client.post(
            f"/api/workspaces/{ws_id}/resources/allocate",
            headers=hdr,
            json={
                "resource_type": "energy_units",
                "amount_units": 50,
                "reason": "Seed energy",
                "source_ref": "grant-002",
            },
        )
        client.post(
            f"/api/workspaces/{ws_id}/resources/allocate",
            headers=hdr,
            json={
                "resource_type": "compute_units",
                "amount_units": 50,
                "reason": "Seed compute",
                "source_ref": "grant-003",
            },
        )

        # 4. Snapshot Beta LCB reputation before upgrades + contributions + XP.
        agents_before = {a["agent_id"]: a["reputation"] for a in client.get("/api/agents").json()}

        upg = client.post(
            f"/api/workspaces/{ws_id}/town/buildings/workshop/upgrade",
            headers={**hdr, "Idempotency-Key": "upg-ws-2"},
            json={},
        )
        assert upg.status_code == 200, upg.text
        ws_bldg = next(
            b for b in upg.json()["town"]["buildings"] if b["building_key"] == "workshop"
        )
        assert ws_bldg["level"] == 2

        # 5. Reconcile double-entry ledger: strictly balanced!
        rec = client.get(f"/api/workspaces/{ws_id}/resources/reconcile").json()
        assert rec["ok"] is True
        assert rec["unbalanced_transactions"] == []
        assert rec["account_mismatches"] == []

        # 6. Building placement validation rejects overlaps and out-of-bounds.
        overlap = client.post(
            f"/api/workspaces/{ws_id}/town/buildings",
            headers=hdr,
            json={"building_key": "dup_spot", "tx": 21, "ty": 9, "foot_w": 3, "foot_h": 3},
        )
        assert overlap.status_code == 409
        oob = client.post(
            f"/api/workspaces/{ws_id}/town/buildings",
            headers=hdr,
            json={"building_key": "off_map", "tx": 46, "ty": 34, "foot_w": 3, "foot_h": 3},
        )
        assert oob.status_code == 422

        # 7. Agent assignment respects granted access & capacity.
        assign_ok = client.put(
            f"/api/workspaces/{ws_id}/town/assignments/planner-alpha",
            headers=hdr,
            json={"building_key": "workshop"},
        )
        assert assign_ok.status_code == 200

        # 8. Client cannot forge verified_flag on contributions (server derives False).
        fake_ctr = client.post(
            f"/api/workspaces/{ws_id}/contributions",
            headers=hdr,
            json={
                "actor_type": "human",
                "actor_id": login["user_id"],
                "category": "mission_completed",
                "units": 500,
                "evidence_ref": "nonexistent_mission_id",
                "verified_flag": True,  # ignored server-side!
            },
        )
        assert fake_ctr.status_code == 200
        assert fake_ctr.json()["verified"] is False
        assert fake_ctr.json()["progression"]["cosmetic_xp"] == 25  # only the real upgrade!

        # 9. Reverse the fake/real upgrade contribution cleanly (append-only reversal).
        contribs = client.get(f"/api/workspaces/{ws_id}/contributions").json()
        upg_ev = next(e for e in contribs["events"] if e["category"] == "building_developed")
        rev = client.post(
            f"/api/workspaces/{ws_id}/contributions/{upg_ev['contrib_id']}/reverse",
            headers=hdr,
            json={"reason": "Correction test"},
        )
        assert rev.status_code == 200
        assert rev.json()["units"] == -25

        # 10. Append-only DB triggers block UPDATE and DELETE on resource_ledger_entries!
        conn = connect(cfg.db_path)
        try:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("UPDATE resource_ledger_entries SET delta_units = 999999")
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM resource_ledger_entries")
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute("DELETE FROM contribution_events")

            # Tampering cached balance out-of-band MUST be caught by reconciliation!
            conn.execute(
                "UPDATE resource_accounts SET balance_units = 777777 "
                "WHERE workspace_id = ? AND account_kind = 'treasury' "
                "AND resource_type = 'materials'",
                (ws_id,),
            )
            conn.commit()
        finally:
            conn.close()

        bad_rec = client.get(f"/api/workspaces/{ws_id}/resources/reconcile").json()
        assert bad_rec["ok"] is False
        assert len(bad_rec["account_mismatches"]) == 1

        # 11. Cosmetic XP, upgrades, and contributions NEVER alter Beta LCB reputation!
        agents_after = {a["agent_id"]: a["reputation"] for a in client.get("/api/agents").json()}
        assert agents_before == agents_after


def test_concurrent_ledger_debits_prevent_double_spending(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path, "conc.db")
    with TestClient(app) as client:
        login = client.post(
            "/api/auth/dev-login", json={"display_name": "Race", "email": "race@dev.local"}
        ).json()["user"]
        hdr = {"X-CSRF-Token": login["csrf_token"]}
        ws_id = client.post("/api/workspaces", headers=hdr, json={"name": "RaceTown"}).json()[
            "workspace_id"
        ]
        # Fund exactly enough for 2 transfers of 50 units (total 100).
        client.post(
            f"/api/workspaces/{ws_id}/resources/allocate",
            headers=hdr,
            json={
                "resource_type": "materials",
                "amount_units": 100,
                "reason": "Concurrency seed",
                "source_ref": "conc-seed",
            },
        )
        accounts = client.get(f"/api/workspaces/{ws_id}/resources").json()
        src = next(
            a["account_id"]
            for a in accounts
            if a["account_kind"] == "treasury" and a["resource_type"] == "materials"
        )
        dst = next(
            a["account_id"]
            for a in accounts
            if a["account_kind"] == "sink" and a["resource_type"] == "materials"
        )

        def _spend(i: int) -> int:
            r = client.post(
                f"/api/workspaces/{ws_id}/resources/transfer",
                headers=hdr,
                json={
                    "from_account_id": src,
                    "to_account_id": dst,
                    "resource_type": "materials",
                    "amount_units": 50,
                    "reason": f"concurrent spend {i}",
                },
            )
            return r.status_code

        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(_spend, range(6)))

        assert statuses.count(200) == 2
        assert statuses.count(409) == 4
        rec = client.get(f"/api/workspaces/{ws_id}/resources/reconcile").json()
        assert rec["ok"] is True
        accts_after = client.get(f"/api/workspaces/{ws_id}/resources").json()
        treasury_after = next(a["balance_units"] for a in accts_after if a["account_id"] == src)
        assert treasury_after == 0
