"""Civilization identity, persistent town buildings, upgrades, and agent occupancy."""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import HTTPException

from agentnet.audit import append_event
from agentnet.auth.permissions import require_agent_access
from agentnet.db import utc_now_iso
from agentnet.economy.contributions import ensure_cosmetic_progression, record_contribution
from agentnet.economy.ledger import (
    LedgerLeg,
    assert_workspace_not_stopped,
    ensure_account,
    ensure_default_workspace_accounts,
    post_balanced_transaction,
)

MAP_WIDTH = 48
MAP_HEIGHT = 36

STARTER_BUILDING_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "building_key": "town_hall",
        "label": "Town Hall",
        "tx": 21,
        "ty": 9,
        "foot_w": 5,
        "foot_h": 4,
        "capacity_agents": 3,
    },
    {
        "building_key": "discovery_plaza",
        "label": "Discovery Plaza",
        "tx": 21,
        "ty": 17,
        "foot_w": 5,
        "foot_h": 5,
        "capacity_agents": 4,
    },
    {
        "building_key": "workshop",
        "label": "Workshop",
        "tx": 12,
        "ty": 17,
        "foot_w": 5,
        "foot_h": 4,
        "capacity_agents": 4,
    },
    {
        "building_key": "verification_tower",
        "label": "Verification Tower",
        "tx": 30,
        "ty": 17,
        "foot_w": 4,
        "foot_h": 4,
        "capacity_agents": 3,
    },
    {
        "building_key": "security_gate",
        "label": "Security Gate",
        "tx": 21,
        "ty": 26,
        "foot_w": 5,
        "foot_h": 3,
        "capacity_agents": 2,
    },
)

ALLOWED_BANNER_THEMES = frozenset({"linen_teal", "forest_gold", "terracotta_slate", "ocean_cream"})
ALLOWED_VISIBILITIES = frozenset({"private", "unlisted", "public_directory"})
ALLOWED_SKINS = frozenset({"default", "timber_warm", "verdigris_copper", "imperial_linen"})


def upgrade_cost_for_level(next_level: int) -> dict[str, int]:
    """Deterministic server-calculated upgrade cost (materials + energy + compute)."""
    lvl = max(2, min(10, int(next_level)))
    return {
        "materials": 20 * (lvl - 1),
        "energy_units": 10 * (lvl - 1),
        "compute_units": 5 * (lvl - 1),
    }


def ensure_civilization_initialized(conn: Any, workspace_id: str) -> dict[str, Any]:
    """Idempotently initialize civilization, starter buildings, progression, & zero accounts."""
    ws = conn.execute(
        "SELECT workspace_id, name, created_by FROM workspaces WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchone()
    if not ws:
        raise HTTPException(status_code=404, detail=f"Workspace {workspace_id!r} not found.")

    ts = utc_now_iso()
    owner_uid = str(ws["created_by"])
    existing = conn.execute(
        "SELECT * FROM civilizations WHERE workspace_id = ?", (workspace_id,)
    ).fetchone()
    if not existing:
        civ_id = f"civ_{secrets.token_hex(6)}"
        conn.execute(
            """
            INSERT OR IGNORE INTO civilizations (
                civilization_id, workspace_id, name, description, motto,
                owner_user_id, status, visibility, banner_theme, created_at, updated_at
            ) VALUES (?, ?, ?, '', '', ?, 'active', 'private', 'linen_teal', ?, ?)
            """,
            (civ_id, workspace_id, str(ws["name"]), owner_uid, ts, ts),
        )

    for tpl in STARTER_BUILDING_TEMPLATES:
        b_id = f"bld_{secrets.token_hex(6)}"
        cost = upgrade_cost_for_level(2)
        conn.execute(
            """
            INSERT OR IGNORE INTO civilization_buildings (
                building_id, workspace_id, building_key, owner_user_id, label,
                tx, ty, foot_w, foot_h, level, construction_state, cosmetic_skin,
                capacity_agents, required_resources_json, visual_state_json, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'operational', 'default', ?, ?, '{}', ?)
            """,
            (
                b_id,
                workspace_id,
                tpl["building_key"],
                owner_uid,
                tpl["label"],
                tpl["tx"],
                tpl["ty"],
                tpl["foot_w"],
                tpl["foot_h"],
                tpl["capacity_agents"],
                json.dumps(cost, separators=(",", ":")),
                ts,
            ),
        )

    ensure_default_workspace_accounts(conn, workspace_id)
    ensure_cosmetic_progression(conn, workspace_id)
    conn.commit()
    row = conn.execute(
        "SELECT * FROM civilizations WHERE workspace_id = ?", (workspace_id,)
    ).fetchone()
    assert row is not None
    return dict(row)


def _footprints_overlap(
    ax: int, ay: int, aw: int, ah: int, bx: int, by: int, bw: int, bh: int
) -> bool:
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def validate_building_placement(
    conn: Any,
    workspace_id: str,
    *,
    tx: int,
    ty: int,
    foot_w: int,
    foot_h: int,
    exclude_building_key: str | None = None,
) -> None:
    """Validate map bounds and reject overlapping building footprints."""
    if tx < 4 or ty < 4 or tx + foot_w > MAP_WIDTH - 4 or ty + foot_h > MAP_HEIGHT - 3:
        raise HTTPException(
            status_code=422, detail="Building placement is outside the buildable town boundary."
        )
    rows = conn.execute(
        "SELECT building_key, tx, ty, foot_w, foot_h "
        "FROM civilization_buildings WHERE workspace_id = ?",
        (workspace_id,),
    ).fetchall()
    for r in rows:
        if exclude_building_key and str(r["building_key"]) == exclude_building_key:
            continue
        if _footprints_overlap(
            tx, ty, foot_w, foot_h, int(r["tx"]), int(r["ty"]), int(r["foot_w"]), int(r["foot_h"])
        ):
            raise HTTPException(
                status_code=409,
                detail=f"Building footprint overlaps existing building {r['building_key']!r}.",
            )


def get_civilization_detail(conn: Any, workspace_id: str) -> dict[str, Any]:
    civ = ensure_civilization_initialized(conn, workspace_id)
    prog = ensure_cosmetic_progression(conn, workspace_id)
    b_count = int(
        conn.execute(
            "SELECT COUNT(*) AS c FROM civilization_buildings WHERE workspace_id = ?",
            (workspace_id,),
        ).fetchone()["c"]
    )
    m_rows = conn.execute(
        """
        SELECT wm.user_id, wm.role, u.display_name, u.avatar_id,
               COALESCE(cmp.civic_title, 'Citizen') AS civic_title
        FROM workspace_members wm
        JOIN users u ON u.user_id = wm.user_id
        LEFT JOIN civilization_member_profiles cmp
          ON cmp.workspace_id = wm.workspace_id AND cmp.user_id = wm.user_id
        WHERE wm.workspace_id = ?
        ORDER BY wm.created_at ASC
        """,
        (workspace_id,),
    ).fetchall()
    return {
        **civ,
        "building_count": b_count,
        "progression": prog,
        "members": [dict(r) for r in m_rows],
        "rbac_authority": "workspace_members (civic_title is display-only)",
    }


def update_civilization(
    conn: Any,
    *,
    workspace_id: str,
    actor_user_id: str,
    name: str | None = None,
    description: str | None = None,
    motto: str | None = None,
    visibility: str | None = None,
    banner_theme: str | None = None,
) -> dict[str, Any]:
    civ = ensure_civilization_initialized(conn, workspace_id)
    new_name = name.strip() if name else str(civ["name"])
    new_desc = description.strip()[:500] if description is not None else str(civ["description"])
    new_motto = motto.strip()[:140] if motto is not None else str(civ["motto"])
    new_vis = visibility if visibility is not None else str(civ["visibility"])
    new_theme = banner_theme if banner_theme is not None else str(civ["banner_theme"])
    if new_vis not in ALLOWED_VISIBILITIES:
        raise HTTPException(status_code=422, detail=f"Invalid visibility {new_vis!r}.")
    if new_theme not in ALLOWED_BANNER_THEMES:
        raise HTTPException(status_code=422, detail=f"Invalid banner_theme {new_theme!r}.")
    ts = utc_now_iso()
    conn.execute(
        """
        UPDATE civilizations
        SET name = ?, description = ?, motto = ?, visibility = ?, banner_theme = ?, updated_at = ?
        WHERE workspace_id = ?
        """,
        (new_name, new_desc, new_motto, new_vis, new_theme, ts, workspace_id),
    )
    append_event(
        conn,
        "civilization.updated",
        f"user:{actor_user_id}",
        {"workspace_id": workspace_id, "name": new_name, "visibility": new_vis},
        created_at=ts,
    )
    conn.commit()
    return get_civilization_detail(conn, workspace_id)


def update_member_civic_title(
    conn: Any,
    *,
    workspace_id: str,
    member_user_id: str,
    civic_title: str,
    actor_user_id: str,
) -> dict[str, Any]:
    exists = conn.execute(
        "SELECT 1 FROM workspace_members WHERE workspace_id = ? AND user_id = ?",
        (workspace_id, member_user_id),
    ).fetchone()
    if not exists:
        raise HTTPException(status_code=404, detail="Member does not belong to this workspace.")
    ts = utc_now_iso()
    clean_title = civic_title.strip()[:48] or "Citizen"
    conn.execute(
        """
        INSERT INTO civilization_member_profiles (workspace_id, user_id, civic_title, joined_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(workspace_id, user_id) DO UPDATE SET civic_title = excluded.civic_title
        """,
        (workspace_id, member_user_id, clean_title, ts),
    )
    append_event(
        conn,
        "civilization.member_title_updated",
        f"user:{actor_user_id}",
        {
            "workspace_id": workspace_id,
            "member_user_id": member_user_id,
            "civic_title": clean_title,
        },
        created_at=ts,
    )
    conn.commit()
    return {"workspace_id": workspace_id, "user_id": member_user_id, "civic_title": clean_title}


def get_town_state(conn: Any, workspace_id: str) -> dict[str, Any]:
    """Authoritative backend town snapshot consumed directly by Phaser 4.3.0 and React UI."""
    civ = ensure_civilization_initialized(conn, workspace_id)
    prog = ensure_cosmetic_progression(conn, workspace_id)
    rows = conn.execute(
        "SELECT * FROM civilization_buildings WHERE workspace_id = ? ORDER BY building_key ASC",
        (workspace_id,),
    ).fetchall()
    assign_rows = conn.execute(
        """
        SELECT caa.building_id, caa.agent_id, caa.slot_index, a.name, a.status
        FROM civilization_agent_assignments caa
        JOIN agents a ON a.agent_id = caa.agent_id
        WHERE caa.workspace_id = ?
        ORDER BY caa.slot_index ASC
        """,
        (workspace_id,),
    ).fetchall()
    by_bldg: dict[str, list[dict[str, Any]]] = {}
    for ar in assign_rows:
        by_bldg.setdefault(str(ar["building_id"]), []).append(
            {
                "agent_id": str(ar["agent_id"]),
                "name": str(ar["name"]),
                "status": str(ar["status"]),
                "slot_index": int(ar["slot_index"]),
            }
        )

    buildings: list[dict[str, Any]] = []
    for r in rows:
        bid = str(r["building_id"])
        lvl = int(r["level"])
        next_cost = upgrade_cost_for_level(lvl + 1) if lvl < 10 else {}
        buildings.append(
            {
                "building_id": bid,
                "building_key": str(r["building_key"]),
                "label": str(r["label"]) or str(r["building_key"]).replace("_", " ").title(),
                "tx": int(r["tx"]),
                "ty": int(r["ty"]),
                "foot_w": int(r["foot_w"]),
                "foot_h": int(r["foot_h"]),
                "level": lvl,
                "construction_state": str(r["construction_state"]),
                "cosmetic_skin": str(r["cosmetic_skin"]),
                "capacity_agents": int(r["capacity_agents"]),
                "next_upgrade_cost": next_cost,
                "assigned_agents": by_bldg.get(bid, []),
                "updated_at": str(r["updated_at"]),
            }
        )

    history = [
        dict(r)
        for r in conn.execute(
            """
            SELECT h.upgrade_id, h.building_id, b.building_key, h.from_level, h.to_level,
                   h.cost_ledger_tx_id, h.requested_by, h.status, h.created_at
            FROM building_upgrade_history h
            JOIN civilization_buildings b ON b.building_id = h.building_id
            WHERE h.workspace_id = ?
            ORDER BY h.created_at DESC
            LIMIT 30
            """,
            (workspace_id,),
        ).fetchall()
    ]

    return {
        "workspace_id": workspace_id,
        "civilization": {
            "civilization_id": str(civ["civilization_id"]),
            "name": str(civ["name"]),
            "motto": str(civ["motto"]),
            "visibility": str(civ["visibility"]),
            "banner_theme": str(civ["banner_theme"]),
            "status": str(civ["status"]),
        },
        "progression": prog,
        "buildings": buildings,
        "upgrade_history": history,
    }


def place_custom_building(
    conn: Any,
    *,
    workspace_id: str,
    owner_user_id: str,
    building_key: str,
    label: str,
    tx: int,
    ty: int,
    foot_w: int = 3,
    foot_h: int = 3,
    capacity_agents: int = 2,
) -> dict[str, Any]:
    assert_workspace_not_stopped(conn, workspace_id)
    ensure_civilization_initialized(conn, workspace_id)
    clean_key = building_key.strip().lower().replace(" ", "_")[:40]
    if not clean_key:
        raise HTTPException(status_code=422, detail="Invalid building_key.")
    validate_building_placement(conn, workspace_id, tx=tx, ty=ty, foot_w=foot_w, foot_h=foot_h)
    exists = conn.execute(
        "SELECT 1 FROM civilization_buildings WHERE workspace_id = ? AND building_key = ?",
        (workspace_id, clean_key),
    ).fetchone()
    if exists:
        raise HTTPException(status_code=409, detail=f"Building {clean_key!r} already exists.")
    bid = f"bld_{secrets.token_hex(6)}"
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO civilization_buildings (
            building_id, workspace_id, building_key, owner_user_id, label,
            tx, ty, foot_w, foot_h, level, construction_state, cosmetic_skin,
            capacity_agents, required_resources_json, visual_state_json, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'operational', 'default', ?, ?, '{}', ?)
        """,
        (
            bid,
            workspace_id,
            clean_key,
            owner_user_id,
            label.strip()[:60] or clean_key.replace("_", " ").title(),
            tx,
            ty,
            foot_w,
            foot_h,
            max(0, min(10, capacity_agents)),
            json.dumps(upgrade_cost_for_level(2), separators=(",", ":")),
            ts,
        ),
    )
    append_event(
        conn,
        "building.placed",
        f"user:{owner_user_id}",
        {"workspace_id": workspace_id, "building_id": bid, "building_key": clean_key},
        created_at=ts,
    )
    conn.commit()
    return get_town_state(conn, workspace_id)


def upgrade_building(
    conn: Any,
    *,
    workspace_id: str,
    building_key: str,
    actor_user_id: str,
    cosmetic_skin: str | None = None,
    idempotency_key: str | None = None,
) -> dict[str, Any]:
    """Atomically debit double-entry upgrade cost and advance building level."""
    assert_workspace_not_stopped(conn, workspace_id)
    ensure_civilization_initialized(conn, workspace_id)

    b_row = conn.execute(
        "SELECT * FROM civilization_buildings WHERE workspace_id = ? AND building_key = ?",
        (workspace_id, building_key),
    ).fetchone()
    if not b_row:
        raise HTTPException(status_code=404, detail=f"Building {building_key!r} not found.")

    if cosmetic_skin:
        prog = ensure_cosmetic_progression(conn, workspace_id)
        if cosmetic_skin not in ALLOWED_SKINS or cosmetic_skin not in prog["unlocked_skins"]:
            raise HTTPException(
                status_code=403,
                detail=f"Cosmetic skin {cosmetic_skin!r} is not unlocked for this town.",
            )

    clean_idem = idempotency_key.strip()[:120] if idempotency_key else None
    if clean_idem:
        prev = conn.execute(
            """
            SELECT * FROM building_upgrade_history
            WHERE workspace_id = ? AND idempotency_key = ?
            """,
            (workspace_id, clean_idem),
        ).fetchone()
        if prev:
            if str(prev["building_id"]) != str(b_row["building_id"]):
                raise HTTPException(
                    status_code=409,
                    detail="Idempotency-Key was already used for a different building upgrade.",
                )
            # Also reject changed cosmetic_skin against ledger_idempotency payload hash.
            if cosmetic_skin is not None:
                from agentnet.identity import canonical_json_bytes, sha256_hex

                expected_hash = sha256_hex(
                    canonical_json_bytes(
                        {
                            "operation": f"building_upgrade:{building_key}",
                            "workspace_id": workspace_id,
                            "from_level": int(prev["from_level"]),
                            "to_level": int(prev["to_level"]),
                            "cost": upgrade_cost_for_level(int(prev["to_level"])),
                            "cosmetic_skin": cosmetic_skin,
                        }
                    )
                )
                idem_row = conn.execute(
                    """
                    SELECT request_hash FROM ledger_idempotency
                    WHERE workspace_id = ? AND idempotency_key = ? AND operation = ?
                    """,
                    (workspace_id, clean_idem, f"building_upgrade:{building_key}"),
                ).fetchone()
                if idem_row and str(idem_row["request_hash"]) != expected_hash:
                    raise HTTPException(
                        status_code=409,
                        detail="Idempotency-Key reused with a different upgrade payload.",
                    )
            return {
                "upgrade": dict(prev),
                "town": get_town_state(conn, workspace_id),
                "idempotent_replay": True,
            }

    from_lvl = int(b_row["level"])
    if from_lvl >= 10:
        raise HTTPException(status_code=409, detail="Building is already at maximum level (10).")

    to_lvl = from_lvl + 1
    cost = upgrade_cost_for_level(to_lvl)
    upgrade_id = f"upg_{secrets.token_hex(6)}"
    legs: list[LedgerLeg] = []
    for res_type, amt in cost.items():
        if amt <= 0:
            continue
        treasury = ensure_account(
            conn,
            workspace_id=workspace_id,
            account_kind="treasury",
            owner_ref=workspace_id,
            resource_type=res_type,
        )
        sink = ensure_account(
            conn,
            workspace_id=workspace_id,
            account_kind="sink",
            owner_ref=workspace_id,
            resource_type=res_type,
        )
        legs.append(
            LedgerLeg(
                workspace_id=workspace_id,
                account_id=str(treasury["account_id"]),
                resource_type=res_type,
                delta_units=-amt,
                entry_kind="consume",
                reason=f"Upgrade {building_key} Lv.{from_lvl} -> Lv.{to_lvl}",
                source_ref=upgrade_id,
            )
        )
        legs.append(
            LedgerLeg(
                workspace_id=workspace_id,
                account_id=str(sink["account_id"]),
                resource_type=res_type,
                delta_units=amt,
                entry_kind="consume",
                reason=f"Upgrade {building_key} Lv.{from_lvl} -> Lv.{to_lvl}",
                source_ref=upgrade_id,
            )
        )

    tx_res = post_balanced_transaction(
        conn,
        auth_workspace_id=workspace_id,
        operation=f"building_upgrade:{building_key}",
        actor_id=f"user:{actor_user_id}",
        legs=legs,
        idempotency_key=clean_idem,
        request_payload={
            "operation": f"building_upgrade:{building_key}",
            "workspace_id": workspace_id,
            "from_level": from_lvl,
            "to_level": to_lvl,
            "cost": cost,
            "cosmetic_skin": cosmetic_skin or str(b_row["cosmetic_skin"]),
        },
        audit_event_type="resource.building_upgrade_debited",
        commit=False,
    )
    try:
        ts = utc_now_iso()
        next_cost = upgrade_cost_for_level(to_lvl + 1) if to_lvl < 10 else {}
        new_cap = min(20, int(b_row["capacity_agents"]) + 1)
        skin = cosmetic_skin or str(b_row["cosmetic_skin"])
        conn.execute(
            """
            UPDATE civilization_buildings
            SET level = ?, capacity_agents = ?, cosmetic_skin = ?,
                required_resources_json = ?, updated_at = ?
            WHERE workspace_id = ? AND building_id = ?
            """,
            (
                to_lvl,
                new_cap,
                skin,
                json.dumps(next_cost, separators=(",", ":")),
                ts,
                workspace_id,
                str(b_row["building_id"]),
            ),
        )
        conn.execute(
            """
            INSERT INTO building_upgrade_history (
                upgrade_id, workspace_id, building_id, from_level, to_level,
                cost_ledger_tx_id, requested_by, status, idempotency_key, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?)
            """,
            (
                upgrade_id,
                workspace_id,
                str(b_row["building_id"]),
                from_lvl,
                to_lvl,
                tx_res["tx_id"],
                actor_user_id,
                clean_idem,
                ts,
            ),
        )
        append_event(
            conn,
            "building.upgraded",
            f"user:{actor_user_id}",
            {
                "workspace_id": workspace_id,
                "building_key": building_key,
                "from_level": from_lvl,
                "to_level": to_lvl,
                "tx_id": tx_res["tx_id"],
            },
            created_at=ts,
        )
        record_contribution(
            conn,
            workspace_id=workspace_id,
            actor_type="human",
            actor_id=actor_user_id,
            category="building_developed",
            units=25,
            evidence_ref=upgrade_id,
            note=f"Upgraded {building_key} to Lv.{to_lvl}",
            commit=False,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {
        "upgrade": {
            "upgrade_id": upgrade_id,
            "building_key": building_key,
            "from_level": from_lvl,
            "to_level": to_lvl,
            "cost_ledger_tx_id": tx_res["tx_id"],
            "cost": cost,
            "status": "completed",
        },
        "town": get_town_state(conn, workspace_id),
        "idempotent_replay": False,
    }


def assign_agent_to_building(
    conn: Any,
    *,
    workspace_id: str,
    agent_id: str,
    building_key: str,
    actor_user_id: str,
) -> dict[str, Any]:
    assert_workspace_not_stopped(conn, workspace_id)
    ensure_civilization_initialized(conn, workspace_id)
    require_agent_access(conn, workspace_id, agent_id, "visible")
    b_row = conn.execute(
        "SELECT * FROM civilization_buildings WHERE workspace_id = ? AND building_key = ?",
        (workspace_id, building_key),
    ).fetchone()
    if not b_row:
        raise HTTPException(status_code=404, detail=f"Building {building_key!r} not found.")
    bid = str(b_row["building_id"])
    cap = int(b_row["capacity_agents"])
    current_assigned = conn.execute(
        """
        SELECT COUNT(*) AS c FROM civilization_agent_assignments
        WHERE workspace_id = ? AND building_id = ? AND agent_id != ?
        """,
        (workspace_id, bid, agent_id),
    ).fetchone()
    if int(current_assigned["c"]) >= cap:
        raise HTTPException(
            status_code=409,
            detail=f"Building {building_key!r} is at full agent capacity ({cap}).",
        )
    slot_idx = int(current_assigned["c"])
    ts = utc_now_iso()
    conn.execute(
        """
        INSERT INTO civilization_agent_assignments (
            workspace_id, agent_id, building_id, slot_index, assigned_by, assigned_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(workspace_id, agent_id) DO UPDATE SET
            building_id = excluded.building_id,
            slot_index = excluded.slot_index,
            assigned_by = excluded.assigned_by,
            assigned_at = excluded.assigned_at
        """,
        (workspace_id, agent_id, bid, slot_idx, actor_user_id, ts),
    )
    append_event(
        conn,
        "building.assignment_changed",
        f"user:{actor_user_id}",
        {"workspace_id": workspace_id, "agent_id": agent_id, "building_key": building_key},
        created_at=ts,
    )
    conn.commit()
    return {
        "workspace_id": workspace_id,
        "agent_id": agent_id,
        "building_key": building_key,
        "slot_index": slot_idx,
    }
