import json
from pathlib import Path
from typing import Any

def normalize_cookies(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert Cookie-Editor JSON export -> Playwright cookie format."""
    out = []
    for c in raw:
        cookie = {
            "name": c["name"],
            "value": c["value"],
            "domain": c.get("domain", ""),
            "path": c.get("path", "/"),
            "httpOnly": c.get("httpOnly", False),
            "secure": c.get("secure", True),
        }
        ss = (c.get("sameSite") or "").lower()
        if ss in ("no_restriction", "none"):
            cookie["sameSite"] = "None"
        elif ss == "strict":
            cookie["sameSite"] = "Strict"
        elif ss == "lax":
            cookie["sameSite"] = "Lax"
        
        if "expirationDate" in c:
            cookie["expires"] = int(c["expirationDate"])
        elif "expires" in c and isinstance(c["expires"], (int, float)):
            cookie["expires"] = int(c["expires"])
            
        if cookie.get("sameSite") == "None":
            cookie["secure"] = True
        out.append(cookie)
    return out

class AuthManager:
    def __init__(self, cookies_path: Path, localstorage_path: Path):
        self.cookies_path = cookies_path
        self.localstorage_path = localstorage_path

    def load_cookies(self) -> list[dict[str, Any]]:
        if not self.cookies_path.exists():
            return []
        raw = json.loads(self.cookies_path.read_text())
        return normalize_cookies(raw)

    def load_localstorage(self) -> dict[str, str]:
        if not self.localstorage_path.exists():
            return {}
        return json.loads(self.localstorage_path.read_text())
