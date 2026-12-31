"""Try the booking site on your computer without AWS. Data is kept in memory only."""
import os
import sys
import types
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.modules.setdefault("boto3", types.ModuleType("boto3"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lambdas"))
os.environ.setdefault("ADMIN_TOKEN", "local-admin-token")
import booking  # noqa: E402


class ConditionFailed(Exception):
    response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class MemoryTable:
    """Just enough of a DynamoDB table, including the two conditions the app uses."""

    def __init__(self, key):
        self.key, self.rows = key, {}

    def scan(self):
        return {"Items": [dict(r) for r in self.rows.values()]}

    def get_item(self, Key):
        row = self.rows.get(Key[self.key])
        return {"Item": dict(row)} if row else {}

    def _check(self, key, condition, values):
        row = self.rows.get(key)
        if condition and condition.startswith("attribute_not_exists") and row:
            raise ConditionFailed()
        if condition == "#c = :c" and (not row or row["code"] != values[":c"]):
            raise ConditionFailed()

    def put_item(self, Item, ConditionExpression=None, ExpressionAttributeValues=None, **_):
        self._check(Item[self.key], ConditionExpression, ExpressionAttributeValues)
        self.rows[Item[self.key]] = dict(Item)

    def delete_item(self, Key, ConditionExpression=None, ExpressionAttributeValues=None, **_):
        self._check(Key[self.key], ConditionExpression, ExpressionAttributeValues)
        self.rows.pop(Key[self.key], None)


class Handler(BaseHTTPRequestHandler):
    def handle_any(self):
        length = int(self.headers.get("Content-Length") or 0)
        res = booking.lambda_handler({
            "rawPath": self.path.split("?")[0],
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": self.rfile.read(length).decode() if length else None,
            "requestContext": {"http": {"method": self.command}}}, None)
        self.send_response(res["statusCode"])
        for name, value in res["headers"].items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(res["body"].encode())

    do_GET = do_POST = do_DELETE = handle_any


if __name__ == "__main__":
    booking._tables.update(GROUNDS_TABLE_NAME=MemoryTable("id"), BOOKINGS_TABLE_NAME=MemoryTable("slot_id"))
    print("Site:  http://localhost:8000")
    print("Staff token:", os.environ["ADMIN_TOKEN"])
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
