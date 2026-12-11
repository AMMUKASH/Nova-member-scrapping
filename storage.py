import json
import os
import secrets
from datetime import datetime, timezone
from typing import Any

from config import (
    DATA_DIR,
    DEFAULT_DAILY_LIMIT,
    DEFAULT_MAX_ATTEMPTS,
    MAX_DELAY_SEC,
    MIN_DELAY_SEC,
    OWNER_ID,
    SESSIONS_DIR,
    STATE_FILE,
)


def _today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _default_state() -> dict[str, Any]:
    return {
        "users": [],
        "sudo_users": [],
        "accounts": [],
        "target_links": [],
        "scraped_members": [],
        "redeem_codes": {},
        "settings": {
            "daily_limit": DEFAULT_DAILY_LIMIT,
            "max_attempts": DEFAULT_MAX_ATTEMPTS,
            "min_delay": MIN_DELAY_SEC,
            "max_delay": MAX_DELAY_SEC,
            "logs_enabled": True,
        },
        "daily_stats": {
            "date": _today_key(),
            "added_today": 0,
            "attempts_today": 0,
        },
    }


class BotStorage:
    def __init__(self, state_path: str = STATE_FILE, sessions_dir: str = SESSIONS_DIR):
        self.state_path = state_path
        self.sessions_dir = sessions_dir
        os.makedirs(DATA_DIR, exist_ok=True)
        os.makedirs(self.sessions_dir, exist_ok=True)
        self.data = self._load()

    def _load(self) -> dict[str, Any]:
        if not os.path.exists(self.state_path):
            initial = _default_state()
            self._save_raw(initial)
            return initial
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
        except (json.JSONDecodeError, OSError):
            loaded = _default_state()

        base = _default_state()
        base.update({k: v for k, v in loaded.items() if k in base})
        base["settings"] = {**base["settings"], **loaded.get("settings", {})}
        base["daily_stats"] = {**base["daily_stats"], **loaded.get("daily_stats", {})}
        self._rollover_day(base)
        return base

    def _rollover_day(self, state: dict[str, Any]) -> None:
        today = _today_key()
        if state["daily_stats"].get("date") != today:
            state["daily_stats"] = {
                "date": today,
                "added_today": 0,
                "attempts_today": 0,
            }
            for acc in state.get("accounts", []):
                acc["added_today"] = 0
                acc["attempts_today"] = 0

    def _save_raw(self, payload: dict[str, Any]) -> None:
        tmp_path = f"{self.state_path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp_path, self.state_path)

    def save(self) -> None:
        self._rollover_day(self.data)
        self._save_raw(self.data)

    def is_owner(self, user_id: int) -> bool:
        return int(user_id) == int(OWNER_ID)

    def is_sudo(self, user_id: int) -> bool:
        return self.is_owner(user_id) or int(user_id) in self.data["sudo_users"]

    def register_user(self, user_id: int) -> bool:
        uid = int(user_id)
        if uid not in self.data["users"]:
            self.data["users"].append(uid)
            self.save()
            return True
        return False

    def toggle_sudo(self, user_id: int) -> bool:
        uid = int(user_id)
        if uid in self.data["sudo_users"]:
            self.data["sudo_users"].remove(uid)
            self.save()
            return False
        self.data["sudo_users"].append(uid)
        self.save()
        return True

    def add_account_record(self, phone: str, string_session: str | None = None, active: bool = True) -> dict[str, Any]:
        acc_id = f"acc_{len(self.data['accounts']) + 1}_{secrets.token_hex(2)}"
        record = {
            "id": acc_id,
            "phone": phone.strip(),
            "string_session": string_session.strip() if string_session else None,
            "active": active,
            "added_today": 0,
            "attempts_today": 0,
        }
        self.data["accounts"].append(record)
        self.save()
        return record

    def add_target_link(self, link: str) -> bool:
        cleaned = link.strip()
        if cleaned and cleaned not in self.data["target_links"]:
            self.data["target_links"].append(cleaned)
            self.save()
            return True
        return False

    def set_scraped_members(self, members: list[dict[str, Any]]) -> None:
        self.data["scraped_members"] = members
        self.save()

    def create_redeem_code(self, code: str | None = None) -> str:
        final_code = (code or f"NOVA-{secrets.token_hex(3).upper()}").strip()
        self.data["redeem_codes"][final_code] = {"claimed_by": None}
        self.save()
        return final_code

    def claim_redeem_code(self, code: str, user_id: int) -> tuple[bool, str]:
        cleaned = code.strip()
        entry = self.data["redeem_codes"].get(cleaned)
        if not entry:
            return False, "Invalid redeem code."
        if entry["claimed_by"] is not None:
            return False, "Code already claimed."
        entry["claimed_by"] = int(user_id)
        if int(user_id) not in self.data["sudo_users"]:
            self.data["sudo_users"].append(int(user_id))
        self.save()
        return True, "Code redeemed! Access granted."

    def record_add_outcome(self, account_id: str | None, added: int, attempted: int) -> None:
        self._rollover_day(self.data)
        self.data["daily_stats"]["added_today"] += added
        self.data["daily_stats"]["attempts_today"] += attempted
        if account_id:
            for acc in self.data["accounts"]:
                if acc["id"] == account_id:
                    acc["added_today"] += added
                    acc["attempts_today"] += attempted
                    break
        self.save()
