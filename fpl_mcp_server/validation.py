"""FPL rule validation logic."""

from typing import List, Dict, Any, Optional, Tuple
from fpl_mcp_server.fpl_client import FPLClient


class FPLValidationError(Exception):
    """Custom exception for FPL validation errors."""
    pass


class FPLValidator:
    """Validates FPL rules and constraints."""
    
    def __init__(self, fpl_client: FPLClient):
        self.fpl_client = fpl_client
        self.bootstrap_data: Optional[Dict[str, Any]] = None
    
    async def _ensure_bootstrap(self):
        """Ensure bootstrap data is loaded."""
        if not self.bootstrap_data:
            self.bootstrap_data = await self.fpl_client.get_bootstrap_static()
    
    def validate_squad_structure(self, squad_player_ids: List[int]) -> Tuple[bool, Optional[str]]:
        """
        Validate squad structure: 2 GK, 5 DEF, 5 MID, 3 FWD.
        
        Returns:
            (is_valid, error_message)
        """
        if len(squad_player_ids) != 15:
            return False, f"Squad must have exactly 15 players, got {len(squad_player_ids)}"
        
        if not self.bootstrap_data:
            return False, "Bootstrap data not loaded"
        
        players = self.bootstrap_data.get("elements", [])
        position_counts = {"GK": 0, "DEF": 0, "MID": 0, "FWD": 0}
        
        for player_id in squad_player_ids:
            player = next((p for p in players if p.get("id") == player_id), None)
            if not player:
                return False, f"Player {player_id} not found"
            
            element_type = player.get("element_type", 0)
            position_map = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
            position = position_map.get(element_type)
            
            if position:
                position_counts[position] += 1
        
        if position_counts["GK"] != 2:
            return False, f"Must have exactly 2 goalkeepers, got {position_counts['GK']}"
        if position_counts["DEF"] != 5:
            return False, f"Must have exactly 5 defenders, got {position_counts['DEF']}"
        if position_counts["MID"] != 5:
            return False, f"Must have exactly 5 midfielders, got {position_counts['MID']}"
        if position_counts["FWD"] != 3:
            return False, f"Must have exactly 3 forwards, got {position_counts['FWD']}"
        
        return True, None
    
    def validate_club_limit(self, squad_player_ids: List[int]) -> Tuple[bool, Optional[str]]:
        """
        Validate max 3 players per club rule.
        
        Returns:
            (is_valid, error_message)
        """
        if not self.bootstrap_data:
            return False, "Bootstrap data not loaded"
        
        players = self.bootstrap_data.get("elements", [])
        club_counts: Dict[int, int] = {}
        
        for player_id in squad_player_ids:
            player = next((p for p in players if p.get("id") == player_id), None)
            if not player:
                return False, f"Player {player_id} not found"
            
            team_id = player.get("team", 0)
            club_counts[team_id] = club_counts.get(team_id, 0) + 1
        
        for team_id, count in club_counts.items():
            if count > 3:
                team = self.fpl_client.get_team_by_id(team_id, self.bootstrap_data)
                team_name = team.get("name", f"Team {team_id}") if team else f"Team {team_id}"
                return False, f"Cannot have more than 3 players from {team_name} (got {count})"
        
        return True, None
    
    def validate_formation(
        self,
        starting_xi: List[int],
        squad_player_ids: List[int]
    ) -> Tuple[bool, Optional[str]]:
        """
        Validate starting XI formation rules.
        
        Rules:
        - Exactly 11 players
        - Exactly 1 GK
        - Minimum 3 DEF
        - DEF: 3-5, MID: 2-5, FWD: 1-3
        
        Returns:
            (is_valid, error_message)
        """
        if len(starting_xi) != 11:
            return False, f"Starting XI must have exactly 11 players, got {len(starting_xi)}"
        
        if not all(pid in squad_player_ids for pid in starting_xi):
            return False, "All starting XI players must be in the squad"
        
        if not self.bootstrap_data:
            return False, "Bootstrap data not loaded"
        
        players = self.bootstrap_data.get("elements", [])
        position_counts = {"GK": 0, "DEF": 0, "MID": 0, "FWD": 0}
        
        for player_id in starting_xi:
            player = next((p for p in players if p.get("id") == player_id), None)
            if not player:
                return False, f"Player {player_id} not found"
            
            element_type = player.get("element_type", 0)
            position_map = {1: "GK", 2: "DEF", 3: "MID", 4: "FWD"}
            position = position_map.get(element_type)
            
            if position:
                position_counts[position] += 1
        
        if position_counts["GK"] != 1:
            return False, f"Starting XI must have exactly 1 goalkeeper, got {position_counts['GK']}"
        if not (3 <= position_counts["DEF"] <= 5):
            return False, f"Starting XI must have 3-5 defenders, got {position_counts['DEF']}"
        if not (2 <= position_counts["MID"] <= 5):
            return False, f"Starting XI must have 2-5 midfielders, got {position_counts['MID']}"
        if not (1 <= position_counts["FWD"] <= 3):
            return False, f"Starting XI must have 1-3 forwards, got {position_counts['FWD']}"
        
        return True, None
    
    def validate_bench(self, bench: List[int], squad_player_ids: List[int]) -> Tuple[bool, Optional[str]]:
        """
        Validate bench structure: 4 players, 1 GK + 3 outfield.
        
        Returns:
            (is_valid, error_message)
        """
        if len(bench) != 4:
            return False, f"Bench must have exactly 4 players, got {len(bench)}"
        
        if not all(pid in squad_player_ids for pid in bench):
            return False, "All bench players must be in the squad"
        
        if not self.bootstrap_data:
            return False, "Bootstrap data not loaded"
        
        players = self.bootstrap_data.get("elements", [])
        gk_count = 0
        
        for player_id in bench:
            player = next((p for p in players if p.get("id") == player_id), None)
            if not player:
                return False, f"Player {player_id} not found"
            
            element_type = player.get("element_type", 0)
            if element_type == 1:  # GK
                gk_count += 1
        
        if gk_count != 1:
            return False, f"Bench must have exactly 1 goalkeeper, got {gk_count}"
        
        return True, None
    
    def validate_lineup_partition(
        self,
        starting_xi: List[int],
        bench: List[int],
        squad_player_ids: List[int],
    ) -> Tuple[bool, Optional[str]]:
        """
        XI + bench must partition the 15-man squad (no overlap, no omissions).
        """
        if len(set(starting_xi)) != len(starting_xi):
            return False, "starting_xi contains duplicate player ids"
        if len(set(bench)) != len(bench):
            return False, "bench contains duplicate player ids"
        overlap = set(starting_xi) & set(bench)
        if overlap:
            return False, f"Player(s) in both XI and bench: {sorted(overlap)}"
        combined = set(starting_xi) | set(bench)
        squad_set = set(squad_player_ids)
        if combined != squad_set:
            missing = squad_set - combined
            extra = combined - squad_set
            parts = []
            if missing:
                parts.append(f"missing from lineup: {sorted(missing)}")
            if extra:
                parts.append(f"not in squad: {sorted(extra)}")
            return False, "Lineup must include every squad player exactly once: " + "; ".join(parts)
        return True, None

    def validate_captain_vice(
        self,
        captain_id: int,
        vice_id: int,
        starting_xi: List[int]
    ) -> Tuple[bool, Optional[str]]:
        """
        Validate captain and vice-captain are in starting XI.
        
        Returns:
            (is_valid, error_message)
        """
        if captain_id not in starting_xi:
            return False, f"Captain {captain_id} must be in starting XI"
        if vice_id not in starting_xi:
            return False, f"Vice-captain {vice_id} must be in starting XI"
        if captain_id == vice_id:
            return False, "Captain and vice-captain must be different players"
        
        return True, None
    
    def calculate_transfer_hit(
        self,
        num_transfers: int,
        free_transfers: int,
        use_wildcard: bool
    ) -> int:
        """
        Calculate transfer hit cost.
        
        Returns:
            Points hit (0 if wildcard, -4 per extra transfer otherwise)
        """
        if use_wildcard:
            return 0
        
        if num_transfers <= free_transfers:
            return 0
        
        extra_transfers = num_transfers - free_transfers
        return -4 * extra_transfers
    
    def calculate_free_transfers(
        self,
        current_free_transfers: int,
        num_transfers: int,
        use_wildcard: bool
    ) -> int:
        """
        Calculate free transfers after transfers.
        
        Rules:
        - Unused transfers roll over (max 5)
        - Wildcard resets to 1
        - Each transfer uses 1 free transfer
        
        Returns:
            New free transfers count
        """
        if use_wildcard:
            return 1  # Reset to 1 after wildcard
        
        if num_transfers == 0:
            # Roll over (max 5)
            return min(current_free_transfers + 1, 5)
        
        used = min(num_transfers, current_free_transfers)
        remaining = current_free_transfers - used
        # Next GW gets 1 base + any remaining
        return min(remaining + 1, 5)
    
    async def validate_transfers(
        self,
        transfers: List[Dict[str, int]],
        current_squad: List[int],
        current_bank: float,
        current_free_transfers: int,
        chips_remaining: Dict[str, int],
        use_wildcard: bool
    ) -> Tuple[bool, Optional[str], Dict[str, Any]]:
        """
        Validate transfers and calculate costs.
        
        Returns:
            (is_valid, error_message, calculation_results)
        """
        await self._ensure_bootstrap()
        
        if not transfers:
            new_ft = self.calculate_free_transfers(current_free_transfers, 0, use_wildcard)
            return True, None, {
                "hit_cost": 0,
                "new_bank": current_bank,
                "new_squad": list(current_squad),
                "new_free_transfers": new_ft,
            }
        
        if use_wildcard and chips_remaining.get("wildcard", 0) == 0:
            return False, "Wildcard not available", {}
        
        # Calculate new squad
        new_squad = current_squad.copy()
        total_cost_change = 0.0
        
        players = self.bootstrap_data.get("elements", [])
        
        for transfer in transfers:
            out_id = transfer.get("out_player_id")
            in_id = transfer.get("in_player_id")
            
            if out_id not in new_squad:
                return False, f"Player {out_id} not in current squad", {}
            
            if in_id in new_squad:
                return False, f"Player {in_id} already in squad", {}
            
            # Get player prices
            out_player = next((p for p in players if p.get("id") == out_id), None)
            in_player = next((p for p in players if p.get("id") == in_id), None)
            
            if not out_player or not in_player:
                return False, f"Player not found in transfer {transfer}", {}
            
            out_price = out_player.get("now_cost", 0) / 10.0
            in_price = in_player.get("now_cost", 0) / 10.0
            
            cost_change = in_price - out_price
            total_cost_change += cost_change
            
            # Update squad
            new_squad.remove(out_id)
            new_squad.append(in_id)
        
        # Check budget
        new_bank = current_bank - total_cost_change
        if new_bank < 0:
            return False, f"Insufficient budget. Need £{abs(new_bank):.1f}m more", {}
        
        # Validate new squad structure
        is_valid, error = self.validate_squad_structure(new_squad)
        if not is_valid:
            return False, f"Squad structure invalid after transfers: {error}", {}
        
        # Validate club limit
        is_valid, error = self.validate_club_limit(new_squad)
        if not is_valid:
            return False, f"Club limit violated after transfers: {error}", {}
        
        # Calculate hit cost
        hit_cost = self.calculate_transfer_hit(len(transfers), current_free_transfers, use_wildcard)
        new_free_transfers = self.calculate_free_transfers(current_free_transfers, len(transfers), use_wildcard)
        
        return True, None, {
            "hit_cost": hit_cost,
            "new_bank": new_bank,
            "new_squad": new_squad,
            "new_free_transfers": new_free_transfers
        }
