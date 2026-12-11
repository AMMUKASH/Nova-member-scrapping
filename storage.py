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
    STATE_FILE,
)


def _today_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _now_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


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
            "privacy_skipped_today": 0,
            "failed_today": 0,
        },
        "total_stats": {
            "total_scraped": 0,
            "total_added": 0,
            "total_attempts": 0,
            "total_privacy_skipped": 0,
            "total_flood_waits": 0,
            "total_failed": 0,
            "last_scrape_source": "None",
            "last_scrape_count": 0,
            "last_scrape_time": "Never",
            "last_add_target": "None",
            "last_add_count": 0,
            "last_add_time": "Never",
        },
    }


class BotStorage:
    def __init__(self, state_path: str = STATE_FILE):
        self.state_path = state_path
        folder = os.path.dirname(self.state_path) or DATA_DIR
        os.makedirs(folder, exist_ok=True)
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
        base["total_stats"] = {**base["total_stats"], **loaded.get("total_stats", {})}
        self._rollover_day(base)
        return base

    def _rollover_day(self, state: dict[str, Any]) -> None:
        today = _today_key()
        if state["daily_stats"].get("date") != today:
            state["daily_stats"] = {
                "date": today,
                "added_today": 0,
                "attempts_today": 0,
                "privacy_skipped_today": 0,
                "failed_today": 0,
            }
            for acc in state.get("accounts", []):
                acc["added_today"] = 0
                acc["attempts_today"] = 0
                acc["privacy_skipped_today"] = 0

    def _save_raw(self, payload: dict[str, Any]) -> None:
        tmp = f"{self.state_path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self.state_path)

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

    def add_account_record(
        self,
        phone: str,
        string_session: str | None = None,
        active: bool = True,
        account_label: str = "",
        tg_user_id: int | None = None,
    ) -> dict[str, Any]:
        cleaned_phone = phone.strip()
        for existing in self.data["accounts"]:
            if existing["phone"] == cleaned_phone:
                existing["string_session"] = (
                    string_session.strip() if string_session else existing.get("string_session")
                )
                existing["active"] = active
                existing["label"] = account_label or existing.get("label", "")
                existing["tg_user_id"] = tg_user_id or existing.get("tg_user_id")
                existing["logged_in_at"] = _now_utc()
                self.save()
                return existing

        acc_id = f"acc_{len(self.data['accounts']) + 1}_{secrets.token_hex(2)}"
        record = {
            "id": acc_id,
            "phone": cleaned_phone,
            "label": account_label,
            "tg_user_id": tg_user_id,
            "logged_in_at": _now_utc(),
            "string_session": string_session.strip() if string_session else None,
            "active": active,
            "added_today": 0,
            "attempts_today": 0,
            "privacy_skipped_today": 0,
            "total_added": 0,
            "total_attempts": 0,
            "total_privacy_skipped": 0,
        }
        self.data["accounts"].append(record)
        self.save()
        return record

    def toggle_account_active(self, acc_id: str) -> dict[str, Any] | None:
        for acc in self.data["accounts"]:
            if acc["id"] == acc_id:
                acc["active"] = not acc.get("active", True)
                self.save()
                return acc
        return None

    def delete_account(self, acc_id: str) -> bool:
        before = len(self.data["accounts"])
        self.data["accounts"] = [a for a in self.data["accounts"] if a["id"] != acc_id]
        if len(self.data["accounts"]) != before:
            self.save()
            return True
        return False

    def add_target_link(self, link: str) -> bool:
        cleaned = link.strip()
        if cleaned and cleaned not in self.data["target_links"]:
            self.data["target_links"].append(cleaned)
            self.save()
            return True
        return False

    def set_scraped_members(self, members: list[dict[str, Any]], source_group: str = "") -> None:
        self.data["scraped_members"] = members
        self.data["total_stats"]["total_scraped"] += len(members)
        self.data["total_stats"]["last_scrape_source"] = source_group or "Unknown"
        self.data["total_stats"]["last_scrape_count"] = len(members)
        self.data["total_stats"]["last_scrape_time"] = _now_utc()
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

    def record_add_outcome(
        self,
        account_id: str | None,
        target_group: str,
        added: int,
        attempted: int,
        privacy_skipped: int,
        flood_waits: int,
        failed: int,
    ) -> None:
        self._rollover_day(self.data)
        self.data["daily_stats"]["added_today"] += added
        self.data["daily_stats"]["attempts_today"] += attempted
        self.data["daily_stats"]["privacy_skipped_today"] += privacy_skipped
        self.data["daily_stats"]["failed_today"] += failed

        ts = self.data["total_stats"]
        ts["total_added"] += added
        ts["total_attempts"] += attempted
        ts["total_privacy_skipped"] += privacy_skipped
        ts["total_flood_waits"] += flood_waits
        ts["total_failed"] += failed
        ts["last_add_target"] = target_group
        ts["last_add_count"] = added
        ts["last_add_time"] = _now_utc()

        if account_id:
            for acc in self.data["accounts"]:
                if acc["id"] == account_id:
                    acc["added_today"] = acc.get("added_today", 0) + added
                    acc["attempts_today"] = acc.get("attempts_today", 0) + attempted
                    acc["privacy_skipped_today"] = acc.get("privacy_skipped_today", 0) + privacy_skipped
                    acc["total_added"] = acc.get("total_added", 0) + added
                    acc["total_attempts"] = acc.get("total_attempts", 0) + attempted
                    acc["total_privacy_skipped"] = acc.get("total_privacy_skipped", 0) + privacy_skipped
                    break
        self.save()
