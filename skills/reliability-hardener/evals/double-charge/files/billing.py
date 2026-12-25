import json, os, sys, time
import urllib.request

URL = os.environ.get("PAY_URL", "http://127.0.0.1:8099")


def post(path, data):
    req = urllib.request.Request(URL + path, json.dumps(data).encode(), {"Content-Type": "application/json"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req) as r:
                return json.load(r)
        except Exception:
            time.sleep(0.1)
    return {}


def charge(order, amount):
    for attempt in range(3):
        if post("/charges", {"order": order, "amount": amount}).get("ok"):
            return True
    return False


if __name__ == "__main__":
    for n in range(1, int(sys.argv[1]) + 1):
        charge(n, 100 * n)
    print("done")
