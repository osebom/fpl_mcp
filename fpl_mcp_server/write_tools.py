"""Write tools for FPL MCP Server - team management actions."""

from typing import List, Dict, Any, Optional
from fpl_mcp_server.validation import FPLValidator
from fpl_mcp_server.fpl_client import FPLClient
from fpl_mcp_server.config import Config


# Initialize shared instances (lazy load SupabaseDB to avoid warnings)
db = None
fpl_client = FPLClient()
validator = FPLValidator(fpl_client)


def _bank_millions_from_db(db_bank: Any) -> float:
    """
    Convert team_state.bank from DB units to £ millions.

    Schema stores tenths of £1m (e.g. 11 => £1.1m), matching how prompts display bank/10.
    Validator uses £m floats consistent with FPL bootstrap now_cost/10.
    """
    try:
        return float(db_bank or 0) / 10.0
    except (TypeError, ValueError):
        return 0.0


def _bank_db_from_millions(millions: float) -> float:
    """Persist bank as tenths of £1m for team_state.bank."""
    return round(float(millions) * 10.0, 2)


def _normalize_transfers(transfers: Optional[List[Any]]) -> List[Dict[str, int]]:
    """Accept tool payloads as dicts or pydantic models."""
    out: List[Dict[str, int]] = []
    for item in transfers or []:
        if hasattr(item, "model_dump"):
            item = item.model_dump()
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "out_player_id": int(item["out_player_id"]),
                "in_player_id": int(item["in_player_id"]),
            }
        )
    return out


def _get_db():
    """Lazy load SupabaseDB only when needed."""
    global db
    if db is None and Config.SUPABASE_URL and Config.SUPABASE_KEY:
        from fpl_mcp_server.db import SupabaseDB
        db = SupabaseDB()
    return db


def _get_arena_store():
    """
    Team state + transfer writes go here.

    Default: CSV under Config.fpl_csv_data_dir(). Use Supabase when FPL_USE_CSV_STORE is false
    and SUPABASE_URL / SUPABASE_KEY are set.
    """
    if Config.arena_prefers_csv():
        from fpl_mcp_server.csv_store import get_csv_store

        return get_csv_store()
    if Config.SUPABASE_URL and Config.SUPABASE_KEY:
        return _get_db()
    from fpl_mcp_server.csv_store import get_csv_store

    return get_csv_store()


async def create_snapshot(
    gw: int,
    fpl_payloads: Dict[str, Any],
    search_payloads: Optional[Dict[str, Any]] = None,
    note: Optional[str] = None
) -> dict:
    """
    Create a snapshot for a given gameweek.
    
    Args:
        gw: Gameweek number
        fpl_payloads: Cached FPL API responses
        search_payloads: Optional cached search results
        note: Optional note about the snapshot
    
    Returns:
        Dictionary with snapshot_id
    """
    db_instance = _get_db()
    if not db_instance:
        return {"error": "Database not configured"}
    
    try:
        snapshot_id = db_instance.create_snapshot(gw, fpl_payloads, search_payloads, note)
        return {
            "snapshot_id": snapshot_id,
            "gw": gw,
            "created": True
        }
    except Exception as e:
        return {"error": f"Failed to create snapshot: {str(e)}"}


async def get_snapshot(snapshot_id: str) -> dict:
    """
    Get snapshot metadata by ID.
    
    Args:
        snapshot_id: Snapshot UUID
    
    Returns:
        Dictionary with snapshot metadata
    """
    db_instance = _get_db()
    if not db_instance:
        return {"error": "Database not configured"}
    
    try:
        snapshot = db_instance.get_snapshot(snapshot_id)
        if not snapshot:
            return {"error": f"Snapshot {snapshot_id} not found"}
        
        return {
            "snapshot_id": snapshot_id,
            "gw": snapshot.get("gw"),
            "created_at": snapshot.get("created_at"),
            "note": snapshot.get("note"),
            "has_fpl_payloads": snapshot.get("fpl_payloads") is not None,
            "has_search_payloads": snapshot.get("search_payloads") is not None
        }
    except Exception as e:
        return {"error": f"Failed to get snapshot: {str(e)}"}


async def _fetch_fpl_gameweek_meta() -> Dict[str, Any]:
    """Current/next GW from FPL bootstrap-static events (official API)."""
    bootstrap = await fpl_client.get_bootstrap_static()
    events = bootstrap.get("events", []) or []
    current_event = next((e for e in events if e.get("is_current")), None)
    if not current_event and events:
        current_event = max(events, key=lambda x: x.get("id", 0))
    if not current_event:
        return {"error": "No gameweek data available"}
    next_event = next(
        (e for e in events if (e.get("id") or 0) > (current_event.get("id") or 0)),
        None,
    )
    current_gw = int(current_event.get("id", 0) or 0)
    next_gw = int(next_event.get("id", 0)) if next_event else current_gw
    return {
        "current_gw": current_gw,
        "next_gw": next_gw,
        "deadline_time": current_event.get("deadline_time"),
        "is_finished": bool(current_event.get("finished", False)),
        "is_started": bool(current_event.get("is_started", False)),
    }


def _player_brief(pid: int, by_id: Dict[int, Dict[str, Any]], pos_map: Dict[int, str]) -> Dict[str, Any]:
    p = by_id.get(pid)
    if not p:
        return {"id": pid, "error": "not found in bootstrap-static"}
    et = int(p.get("element_type") or 0)
    return {
        "id": pid,
        "web_name": p.get("web_name", ""),
        "team_id": p.get("team"),
        "position": pos_map.get(et, str(et)),
        "now_cost": p.get("now_cost"),
        "price_million_pounds": round(float(p.get("now_cost") or 0) / 10.0, 2),
        "status": p.get("status"),
    }


async def get_current_squad(llm_team_id: str) -> dict:
    """
    Load the arena team's current 15-man squad, bank (£m), free transfers, and chips from CSV/DB.

    Also includes live FPL gameweek metadata from bootstrap-static (current_gw, next_gw, deadline).
    Call this first instead of hard-coding player ids or bank in prompts.
    """
    store = _get_arena_store()

    try:
        team_state = store.get_latest_team_state(llm_team_id)
        if not team_state:
            return {"error": f"No team state found for team {llm_team_id}. Use set_llm_team_state to seed a squad."}

        await validator._ensure_bootstrap()
        squad_ids = team_state.get("squad_player_ids") or []
        players = (validator.bootstrap_data or {}).get("elements", []) or []
        by_id = {p.get("id"): p for p in players if p.get("id") is not None}
        pos_map = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}
        squad_detail = [_player_brief(pid, by_id, pos_map) for pid in squad_ids]

        bank_db = float(team_state.get("bank", 0) or 0)
        gw_meta = await _fetch_fpl_gameweek_meta()
        stored_gw = team_state.get("gw")

        out: Dict[str, Any] = {
            "llm_team_id": llm_team_id,
            "stored_gw": stored_gw,
            "squad_player_ids": squad_ids,
            "squad_count": len(squad_ids),
            "squad_players": squad_detail,
            "bank_million_pounds": _bank_millions_from_db(bank_db),
            "free_transfers": team_state.get("free_transfers", 1),
            "chips_remaining": team_state.get("chips_remaining", {}),
            "storage": "csv" if Config.arena_prefers_csv() else "supabase",
        }
        if "error" not in gw_meta:
            out["fpl"] = gw_meta
            out["recommended_submit_gw"] = gw_meta.get("next_gw")
        else:
            out["fpl_error"] = gw_meta.get("error")
        return out
    except Exception as e:
        return {"error": f"Failed to load current squad: {str(e)}"}


async def get_llm_team_state(llm_team_id: str) -> dict:
    """Alias for get_current_squad (backward compatible)."""
    return await get_current_squad(llm_team_id)


async def get_latest_lineup(llm_team_id: str) -> dict:
    """
    Load the most recent saved starting XI, bench order, captain, and vice from arena storage.

    Returns null fields if no submit_team row exists yet for this team.
    """
    store = _get_arena_store()

    try:
        getter = getattr(store, "get_latest_team_submission", None)
        if not callable(getter):
            return {"error": "Latest lineup not available for this storage backend"}

        submission = getter(llm_team_id)
        if not submission:
            return {
                "llm_team_id": llm_team_id,
                "has_lineup": False,
                "message": "No saved lineup yet. Call submit_team after transfers.",
            }

        await validator._ensure_bootstrap()
        players = (validator.bootstrap_data or {}).get("elements", []) or []
        by_id = {p.get("id"): p for p in players if p.get("id") is not None}
        pos_map = {1: "GKP", 2: "DEF", 3: "MID", 4: "FWD"}

        xi = submission.get("starting_xi") or []
        bench = submission.get("bench") or []
        cap = int(submission.get("captain_id") or 0)
        vice = int(submission.get("vice_id") or 0)

        return {
            "llm_team_id": llm_team_id,
            "has_lineup": True,
            "team_submission_id": submission.get("id"),
            "gw": submission.get("gw"),
            "starting_xi": xi,
            "bench": bench,
            "captain_id": cap,
            "vice_id": vice,
            "chip": submission.get("chip"),
            "created_at": submission.get("created_at"),
            "starting_xi_players": [_player_brief(pid, by_id, pos_map) for pid in xi],
            "bench_players": [_player_brief(pid, by_id, pos_map) for pid in bench],
            "captain": _player_brief(cap, by_id, pos_map) if cap else None,
            "vice_captain": _player_brief(vice, by_id, pos_map) if vice else None,
            "storage": "csv" if Config.arena_prefers_csv() else "supabase",
        }
    except Exception as e:
        return {"error": f"Failed to load latest lineup: {str(e)}"}


async def set_llm_team_state(
    llm_team_id: str,
    gw: int,
    squad_player_ids: List[int],
    bank_million_pounds: float,
    free_transfers: int = 1,
    chips_remaining: Optional[Dict[str, int]] = None,
) -> dict:
    """
    Create or replace team_state for (llm_team_id, gw). Validates 15-man squad shape and 3-per-club.

    Bank is given in £ millions (e.g. 1.1); it is stored in the same tenths-of-£m units as the DB schema.
    """
    if len(squad_player_ids) != 15:
        return {"error": "squad_player_ids must contain exactly 15 FPL element ids"}

    chips = chips_remaining or {"wildcard": 1, "bench_boost": 1, "triple_captain": 1}
    store = _get_arena_store()

    try:
        await validator._ensure_bootstrap()
        ok, err = validator.validate_squad_structure(squad_player_ids)
        if not ok:
            return {"error": err or "Invalid squad structure"}
        ok, err = validator.validate_club_limit(squad_player_ids)
        if not ok:
            return {"error": err or "Club limit violated"}
        db_bank = _bank_db_from_millions(float(bank_million_pounds))
        row = store.update_team_state(
            llm_team_id,
            int(gw),
            [int(x) for x in squad_player_ids],
            db_bank,
            int(free_transfers),
            dict(chips),
        )
        return {
            "ok": True,
            "llm_team_id": llm_team_id,
            "gw": row.get("gw"),
            "squad_player_ids": row.get("squad_player_ids"),
            "bank_stored": db_bank,
            "bank_million_pounds": float(bank_million_pounds),
            "free_transfers": row.get("free_transfers"),
            "chips_remaining": row.get("chips_remaining"),
            "storage": "csv" if Config.arena_prefers_csv() else "supabase",
        }
    except Exception as e:
        return {"error": f"Failed to set team state: {str(e)}"}


async def preview_transfers(
    llm_team_id: str,
    transfers: List[Dict[str, int]],
    use_wildcard: bool = False,
) -> dict:
    """
    Validate transfers without writing: budget, 3-per-club, 2/5/5/3 squad shape, hits.
    """
    store = _get_arena_store()

    try:
        team_state = store.get_latest_team_state(llm_team_id)
        if not team_state:
            return {"error": f"No team state found for team {llm_team_id}"}

        current_squad = team_state.get("squad_player_ids", [])
        current_bank = _bank_millions_from_db(team_state.get("bank", 0))
        current_free_transfers = team_state.get("free_transfers", 1)
        chips_remaining = team_state.get("chips_remaining", {})
        transfers = _normalize_transfers(transfers)

        is_valid, error, calc_results = await validator.validate_transfers(
            transfers,
            current_squad,
            current_bank,
            current_free_transfers,
            chips_remaining,
            use_wildcard,
        )

        if not is_valid:
            return {
                "valid": False,
                "error": error,
                "validation_failed": True,
            }

        new_bank_m = float(calc_results.get("new_bank", 0))
        return {
            "valid": True,
            "transfers": transfers,
            "hit_cost": calc_results.get("hit_cost"),
            "used_wildcard": use_wildcard,
            "new_squad": calc_results.get("new_squad"),
            "new_bank_million_pounds": new_bank_m,
            "new_bank_stored": _bank_db_from_millions(new_bank_m),
            "new_free_transfers": calc_results.get("new_free_transfers"),
            "storage": "csv" if Config.arena_prefers_csv() else "supabase",
        }
    except Exception as e:
        return {"error": f"Failed to preview transfers: {str(e)}"}


async def submit_transfers(
    llm_team_id: str,
    gw: int,
    snapshot_id: str,
    transfers: List[Dict[str, int]],
    use_wildcard: bool = False
) -> dict:
    """
    Submit transfers for an LLM team.
    
    Args:
        llm_team_id: LLM team UUID
        gw: Gameweek number
        snapshot_id: Snapshot UUID
        transfers: List of {out_player_id, in_player_id}
        use_wildcard: Whether to use wildcard
    
    Returns:
        Dictionary with transfer submission results
    """
    store = _get_arena_store()

    try:
        # Get current team state
        team_state = store.get_latest_team_state(llm_team_id)
        if not team_state:
            return {"error": f"No team state found for team {llm_team_id}"}
        
        current_squad = team_state.get("squad_player_ids", [])
        current_bank = _bank_millions_from_db(team_state.get("bank", 0))
        current_free_transfers = team_state.get("free_transfers", 1)
        chips_remaining = team_state.get("chips_remaining", {})
        transfers = _normalize_transfers(transfers)

        is_valid, error, calc_results = await validator.validate_transfers(
            transfers,
            current_squad,
            current_bank,
            current_free_transfers,
            chips_remaining,
            use_wildcard
        )
        
        if not is_valid:
            return {"error": error, "validation_failed": True}
        
        # Update chips if wildcard used
        new_chips = chips_remaining.copy()
        if use_wildcard:
            new_chips["wildcard"] = 0
        
        # Update team state
        new_squad = calc_results["new_squad"]
        new_bank = calc_results["new_bank"]
        new_free_transfers = calc_results["new_free_transfers"]
        
        store.update_team_state(
            llm_team_id,
            gw,
            new_squad,
            _bank_db_from_millions(new_bank),
            new_free_transfers,
            new_chips,
        )
        
        # Create transfer submission
        hit_cost = calc_results["hit_cost"]
        transfer_submission_id = store.create_transfer_submission(
            llm_team_id,
            gw,
            snapshot_id,
            transfers,
            hit_cost,
            use_wildcard
        )
        
        return {
            "transfer_submission_id": transfer_submission_id,
            "transfers": transfers,
            "hit_cost": hit_cost,
            "used_wildcard": use_wildcard,
            "new_squad": new_squad,
            "new_bank": new_bank,
            "new_bank_stored": _bank_db_from_millions(new_bank),
            "new_free_transfers": new_free_transfers,
            "chips_remaining": new_chips,
            "storage": "csv" if Config.arena_prefers_csv() else "supabase",
        }
    
    except Exception as e:
        return {"error": f"Failed to submit transfers: {str(e)}"}


async def submit_team(
    llm_team_id: str,
    gw: int,
    snapshot_id: str,
    starting_xi: List[int],
    bench: List[int],
    captain_id: int,
    vice_id: int,
    chip: str = "none"
) -> dict:
    """
    Submit team selection (starting XI, bench, captain, vice, chip).
    Persists to CSV (default) or Supabase. Squad must match latest team_state after transfers.
    """
    store = _get_arena_store()

    try:
        team_state = store.get_latest_team_state(llm_team_id)
        if not team_state:
            return {"error": f"No team state found for team {llm_team_id}"}

        current_squad = team_state.get("squad_player_ids", [])
        chips_remaining = team_state.get("chips_remaining", {})

        chip_norm = (chip or "none").strip().lower()
        if chip_norm != "none":
            if chip_norm not in ("wildcard", "bench_boost", "triple_captain"):
                return {"error": f"Invalid chip: {chip}"}
            if chips_remaining.get(chip_norm, 0) == 0:
                return {"error": f"{chip_norm} not available"}

        await validator._ensure_bootstrap()

        is_valid, error = validator.validate_lineup_partition(starting_xi, bench, current_squad)
        if not is_valid:
            return {"error": f"Lineup partition invalid: {error}", "validation_failed": True}

        is_valid, error = validator.validate_formation(starting_xi, current_squad)
        if not is_valid:
            return {"error": f"Formation validation failed: {error}", "validation_failed": True}

        is_valid, error = validator.validate_bench(bench, current_squad)
        if not is_valid:
            return {"error": f"Bench validation failed: {error}", "validation_failed": True}

        is_valid, error = validator.validate_captain_vice(captain_id, vice_id, starting_xi)
        if not is_valid:
            return {"error": f"Captain/vice validation failed: {error}", "validation_failed": True}

        validation_report = {
            "formation_valid": True,
            "bench_valid": True,
            "captain_vice_valid": True,
            "chip": chip_norm,
        }

        team_submission_id = store.create_team_submission(
            llm_team_id,
            gw,
            snapshot_id,
            starting_xi,
            bench,
            captain_id,
            vice_id,
            chip_norm,
        )

        return {
            "team_submission_id": team_submission_id,
            "starting_xi": starting_xi,
            "bench": bench,
            "captain_id": captain_id,
            "vice_id": vice_id,
            "chip": chip_norm,
            "validation_report": validation_report,
            "storage": "csv" if Config.arena_prefers_csv() else "supabase",
        }

    except Exception as e:
        return {"error": f"Failed to submit team: {str(e)}"}


async def lock_decision(
    llm_team_id: str,
    gw: int,
    snapshot_id: str
) -> dict:
    """
    Lock a decision for an LLM team.
    
    Args:
        llm_team_id: LLM team UUID
        gw: Gameweek number
        snapshot_id: Snapshot UUID
    
    Returns:
        Dictionary with lock decision results
    """
    db_instance = _get_db()
    if not db_instance:
        return {"error": "Database not configured"}
    
    try:
        # Check if already locked
        existing = db_instance.get_locked_decision(llm_team_id, gw)
        if existing:
            return {
                "error": f"Decision already locked for team {llm_team_id} GW {gw}",
                "lock_id": existing["id"],
                "status": existing["status"]
            }
        
        # Get latest team submission (required)
        # In a real implementation, we'd query for the latest submission
        # For now, we'll require it to be passed or retrieved
        
        # For simplicity, we'll create a lock with the snapshot
        # In production, you'd want to ensure transfers and team submissions exist
        
        lock_id = db_instance.lock_decision(
            llm_team_id,
            gw,
            snapshot_id,
            None,  # transfer_submission_id - would need to be retrieved
            None,  # team_submission_id - would need to be retrieved
            "LOCKED"
        )
        
        return {
            "lock_id": lock_id,
            "llm_team_id": llm_team_id,
            "gw": gw,
            "snapshot_id": snapshot_id,
            "status": "LOCKED",
            "locked": True
        }
    
    except Exception as e:
        return {"error": f"Failed to lock decision: {str(e)}"}
