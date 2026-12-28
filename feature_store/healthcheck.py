"""Read through Feast, because its own /health says it is well even without Redis."""

import json
from http.client import HTTPConnection


def main() -> int:
    connection = HTTPConnection("127.0.0.1", 6566, timeout=4)
    body = json.dumps({"features": ["stack_check:value"], "entities": {"check_id": ["health"]}})
    headers = {"Content-Type": "application/json"}
    connection.request("POST", "/get-online-features", body, headers)
    return 0 if connection.getresponse().status == 200 else 1


# Feast imports every Python file of this folder when it applies the definitions.
if __name__ == "__main__":
    raise SystemExit(main())
