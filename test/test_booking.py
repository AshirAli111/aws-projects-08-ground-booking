import json
import os
import sys
import unittest
from datetime import timedelta

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.join(ROOT, "local"))
os.environ["ADMIN_TOKEN"] = TOKEN = "secret-token-123"
import server  # noqa: E402

app = server.booking


def call(method, path, body=None, token=None):
    res = app.lambda_handler({
        "rawPath": path, "headers": {"x-admin-token": token} if token else {},
        "body": json.dumps(body) if body is not None else None,
        "requestContext": {"http": {"method": method}}}, None)
    data = res["body"]
    return res["statusCode"], json.loads(data) if data.startswith("{") else data


class Tests(unittest.TestCase):
    def setUp(self):
        app._tables.update(GROUNDS_TABLE_NAME=server.MemoryTable("id"),
                           BOOKINGS_TABLE_NAME=server.MemoryTable("slot_id"))
        call("POST", "/api/grounds/sample", token=TOKEN)
        self.day = (app.now().date() + timedelta(days=1)).isoformat()

    def book(self, **changes):
        body = {"groundId": "g1", "date": self.day, "hour": 19, "customer": "Ali", "phone": "0300 1234567"}
        body.update(changes)
        return call("POST", "/api/bookings", body)

    def test_page_is_served(self):
        self.assertEqual(call("GET", "/")[0], 200)

    def test_staff_routes_need_token(self):
        for method, path in (("GET", "/api/bookings"), ("GET", "/api/session"), ("POST", "/api/confirm"),
                             ("POST", "/api/remove-booking"), ("POST", "/api/grounds"),
                             ("POST", "/api/grounds/sample"), ("DELETE", "/api/grounds/g1")):
            self.assertEqual(call(method, path, {})[0], 401, path)

    def test_hour_cannot_be_booked_twice(self):
        self.assertEqual(self.book()[0], 200)
        self.assertEqual(self.book()[0], 409)
        self.assertEqual(self.book(groundId="g2")[0], 200)
        slots = call("GET", f"/api/slots/g1/{self.day}")[1]["slots"]
        self.assertFalse(next(s for s in slots if s["hour"] == 19)["free"])

    def test_evening_price(self):
        self.assertEqual(self.book(hour=10)[1]["price"], 2500)
        self.assertEqual(self.book(hour=18)[1]["price"], 3500)

    def test_bad_bookings_are_rejected(self):
        past = (app.now().date() - timedelta(days=1)).isoformat()
        far = (app.now().date() + timedelta(days=30)).isoformat()
        for changes in ({"date": past}, {"date": far}, {"date": "soon"}, {"hour": 3},
                        {"hour": 24}, {"phone": "abc"}, {"customer": ""}):
            self.assertEqual(self.book(**changes)[0], 400, changes)

    def test_customer_cancel_frees_the_hour(self):
        code = self.book()[1]["code"]
        data = call("GET", "/api/booking/" + code)[1]
        self.assertFalse({"customer", "phone"} & set(data))
        self.assertEqual(call("GET", "/api/booking/" + code[:-8] + "00000000")[0], 404)
        self.assertEqual(call("POST", "/api/cancel", {"code": code})[0], 200)
        self.assertEqual(self.book()[0], 200)
        self.assertEqual(call("POST", "/api/cancel", {"code": code})[0], 404)  # old code is dead

    def test_only_staff_can_cancel_confirmed(self):
        code = self.book()[1]["code"]
        self.assertEqual(call("POST", "/api/confirm", {"code": code}, TOKEN)[0], 200)
        self.assertEqual(call("POST", "/api/cancel", {"code": code})[0], 409)
        self.assertEqual(call("POST", "/api/remove-booking", {"code": code}, TOKEN)[0], 200)


if __name__ == "__main__":
    unittest.main()
