import os
import urllib.request


def main() -> None:
    url = os.getenv("HEALTH_URL", "").strip()
    if not url:
        port = os.getenv("PORT", "8080").strip() or "8080"
        url = f"http://127.0.0.1:{port}/"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            print(f"Ping {url} -> {resp.status}")
    except Exception as exc:
        print(f"Ping failed ({url}): {exc}")


if __name__ == "__main__":
    main()
