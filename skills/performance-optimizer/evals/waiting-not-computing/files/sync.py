import json
import urllib.request

API = "http://127.0.0.1:8077/records/"

def checksum(text):
    total = 0
    for ch in text.encode():
        total = (total * 31 + ch) % 1000003
    return total

def fetch(n):
    with urllib.request.urlopen(API + str(n)) as r:
        return json.load(r)

def main():
    out = []
    for n in range(80):
        rec = fetch(n)
        out.append((rec["id"], checksum(rec["body"])))
    for row in out:
        print(*row)

main()
