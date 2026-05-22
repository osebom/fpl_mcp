"""CSV-backed persistence for LLM arena team state and transfer submissions."""

from __future__ import annotations

import csv
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fpl_mcp_server.config import Config

_TEAM_STATE_HEADERS = (
    "llm_team_id",
    "gw",
    "squad_player_ids",
    "bank",
    "free_transfers",
    "chips_remaining",
    "updated_at",
)

_TRANSFER_HEADERS = (
    "id",
    "llm_team_id",
    "gw",
    "snapshot_id",
    "transfers",
    "hit_cost",
    "used_wildcard",
    "created_at",
)

_TEAM_SUBMISSION_HEADERS = (
    "id",
    "llm_team_id",
    "gw",
    "snapshot_id",
    "starting_xi",
    "bench",
    "captain_id",
    "vice_id",
    "chip",
    "created_at",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class CsvArenaStore:
    """
    Persists team_state and transfer_submissions to CSV files under FPL_CSV_DATA_DIR.

    Bank is stored in tenths of £1m (e.g. 11 => £1.1m), matching the Supabase migration comment.
    """

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self._data_dir = Path(data_dir) if data_dir is not None else Config.fpl_csv_data_dir()
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._team_path = self._data_dir / "team_state.csv"
        self._transfers_path = self._data_dir / "transfer_submissions.csv"
        self._team_submissions_path = self._data_dir / "team_submissions.csv"
        self._lock = threading.Lock()

    def _read_team_rows(self) -> List[Dict[str, Any]]:
        if not self._team_path.exists():
            return []
        with self._team_path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            return list(reader)

    def _write_team_rows(self, rows: List[Dict[str, Any]]) -> None:
        with self._team_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(_TEAM_STATE_HEADERS))
            writer.writeheader()
            for r in rows:
                writer.writerow({k: r.get(k, "") for k in _TEAM_STATE_HEADERS})

    def get_latest_team_state(self, llm_team_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            rows = self._read_team_rows()
        matching = [r for r in rows if str(r.get("llm_team_id", "")).strip() == str(llm_team_id).strip()]
        if not matching:
            return None

        def _gw(row: Dict[str, Any]) -> int:
            try:
                return int(row.get("gw") or 0)
            except (TypeError, ValueError):
                return 0

        best = max(matching, key=_gw)
        return self._normalize_team_row(best)

    def get_team_state(self, llm_team_id: str, gw: int) -> Optional[Dict[str, Any]]:
        with self._lock:
            rows = self._read_team_rows()
        for r in rows:
            if str(r.get("llm_team_id", "")).strip() == str(llm_team_id).strip() and int(r.get("gw") or 0) == int(gw):
                return self._normalize_team_row(r)
        return None

    @staticmethod
    def _normalize_team_row(row: Dict[str, Any]) -> Dict[str, Any]:
        squad_raw = row.get("squad_player_ids") or "[]"
        try:
            squad = json.loads(squad_raw) if isinstance(squad_raw, str) else squad_raw
        except json.JSONDecodeError:
            squad = []
        chips_raw = row.get("chips_remaining") or "{}"
        try:
            chips = json.loads(chips_raw) if isinstance(chips_raw, str) else chips_raw
        except json.JSONDecodeError:
            chips = {}
        if not isinstance(squad, list):
            squad = []
        if not isinstance(chips, dict):
            chips = {}
        try:
            bank = float(row.get("bank") or 0)
        except (TypeError, ValueError):
            bank = 0.0
        try:
            ft = int(row.get("free_transfers") or 1)
        except (TypeError, ValueError):
            ft = 1
        try:
            gw = int(row.get("gw") or 0)
        except (TypeError, ValueError):
            gw = 0
        squad_ids: List[int] = []
        for x in squad:
            try:
                squad_ids.append(int(x))
            except (TypeError, ValueError):
                continue

        return {
            "llm_team_id": str(row.get("llm_team_id", "")).strip(),
            "gw": gw,
            "squad_player_ids": squad_ids,
            "bank": bank,
            "free_transfers": ft,
            "chips_remaining": chips,
            "updated_at": row.get("updated_at", ""),
        }

    def update_team_state(
        self,
        llm_team_id: str,
        gw: int,
        squad_player_ids: List[int],
        bank: float,
        free_transfers: int,
        chips_remaining: Dict[str, int],
        team_value: Optional[float] = None,
    ) -> Dict[str, Any]:
        _ = team_value  # reserved for parity with Supabase signature
        row_out = {
            "llm_team_id": str(llm_team_id).strip(),
            "gw": str(int(gw)),
            "squad_player_ids": json.dumps([int(x) for x in squad_player_ids]),
            "bank": str(round(float(bank), 2)),
            "free_transfers": str(int(free_transfers)),
            "chips_remaining": json.dumps(chips_remaining or {}),
            "updated_at": _utc_now_iso(),
        }
        with self._lock:
            rows = self._read_team_rows()
            kept = [
                r
                for r in rows
                if not (
                    str(r.get("llm_team_id", "")).strip() == str(llm_team_id).strip()
                    and int(r.get("gw") or 0) == int(gw)
                )
            ]
            kept.append(row_out)
            self._write_team_rows(kept)
        return self._normalize_team_row(row_out)

    def create_transfer_submission(
        self,
        llm_team_id: str,
        gw: int,
        snapshot_id: str,
        transfers: List[Dict[str, int]],
        hit_cost: int,
        used_wildcard: bool,
    ) -> str:
        tid = str(uuid.uuid4())
        row = {
            "id": tid,
            "llm_team_id": str(llm_team_id).strip(),
            "gw": str(int(gw)),
            "snapshot_id": str(snapshot_id or ""),
            "transfers": json.dumps(transfers or []),
            "hit_cost": str(int(hit_cost)),
            "used_wildcard": "1" if used_wildcard else "0",
            "created_at": _utc_now_iso(),
        }
        with self._lock:
            new_file = not self._transfers_path.exists()
            with self._transfers_path.open("a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(_TRANSFER_HEADERS))
                if new_file:
                    writer.writeheader()
                writer.writerow(row)
        return tid

    def get_latest_team_submission(self, llm_team_id: str) -> Optional[Dict[str, Any]]:
        """Most recent team_submissions row for this team (by gw, then created_at)."""
        if not self._team_submissions_path.exists():
            return None
        with self._lock:
            with self._team_submissions_path.open(newline="", encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
        matching = [
            r for r in rows if str(r.get("llm_team_id", "")).strip() == str(llm_team_id).strip()
        ]
        if not matching:
            return None

        def _sort_key(r: Dict[str, Any]) -> tuple:
            try:
                gw = int(r.get("gw") or 0)
            except (TypeError, ValueError):
                gw = 0
            return (gw, r.get("created_at") or "")

        best = max(matching, key=_sort_key)
        return self._normalize_team_submission_row(best)

    @staticmethod
    def _normalize_team_submission_row(row: Dict[str, Any]) -> Dict[str, Any]:
        def _parse_ids(raw: Any) -> List[int]:
            try:
                data = json.loads(raw) if isinstance(raw, str) else raw
            except json.JSONDecodeError:
                return []
            if not isinstance(data, list):
                return []
            out: List[int] = []
            for x in data:
                try:
                    out.append(int(x))
                except (TypeError, ValueError):
                    continue
            return out

        try:
            gw = int(row.get("gw") or 0)
        except (TypeError, ValueError):
            gw = 0
        try:
            captain_id = int(row.get("captain_id") or 0)
        except (TypeError, ValueError):
            captain_id = 0
        try:
            vice_id = int(row.get("vice_id") or 0)
        except (TypeError, ValueError):
            vice_id = 0

        return {
            "id": str(row.get("id", "")).strip(),
            "llm_team_id": str(row.get("llm_team_id", "")).strip(),
            "gw": gw,
            "snapshot_id": row.get("snapshot_id", ""),
            "starting_xi": _parse_ids(row.get("starting_xi")),
            "bench": _parse_ids(row.get("bench")),
            "captain_id": captain_id,
            "vice_id": vice_id,
            "chip": str(row.get("chip") or "none").strip().lower(),
            "created_at": row.get("created_at", ""),
        }

    def create_team_submission(
        self,
        llm_team_id: str,
        gw: int,
        snapshot_id: str,
        starting_xi: List[int],
        bench: List[int],
        captain_id: int,
        vice_id: int,
        chip: str,
    ) -> str:
        tid = str(uuid.uuid4())
        row = {
            "id": tid,
            "llm_team_id": str(llm_team_id).strip(),
            "gw": str(int(gw)),
            "snapshot_id": str(snapshot_id or ""),
            "starting_xi": json.dumps([int(x) for x in starting_xi]),
            "bench": json.dumps([int(x) for x in bench]),
            "captain_id": str(int(captain_id)),
            "vice_id": str(int(vice_id)),
            "chip": str(chip or "none"),
            "created_at": _utc_now_iso(),
        }
        with self._lock:
            new_file = not self._team_submissions_path.exists()
            with self._team_submissions_path.open("a", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=list(_TEAM_SUBMISSION_HEADERS))
                if new_file:
                    writer.writeheader()
                writer.writerow(row)
        return tid


_csv_singleton: Optional[CsvArenaStore] = None
_csv_singleton_lock = threading.Lock()


def get_csv_store() -> CsvArenaStore:
    global _csv_singleton
    with _csv_singleton_lock:
        if _csv_singleton is None:
            _csv_singleton = CsvArenaStore()
        return _csv_singleton
