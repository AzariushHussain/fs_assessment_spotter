import json
from gzip import decompress


def read_response_json(response):
    if response.headers.get("Content-Encoding", "").lower() == "gzip":
        return json.loads(decompress(response.read()))
    return json.load(response)
