"""Ground Booking Lambda."""
import base64
import hmac
import json
import logging
import os
import re
import secrets
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import boto3

logger = logging.getLogger()
logger.setLevel(logging.INFO)
_tables = {}

PKT = timezone(timedelta(hours=5))  # Pakistan time; Lambda clocks run on UTC
HOURS = range(8, 24)                # first slot 08:00, last slot 23:00
PEAK_FROM = 18
DAYS_AHEAD = 14
SAMPLE_GROUNDS = (  # placeholders: id, name, day price, evening price
    ("g1", "Futsal Court", 2500, 3500),
    ("g2", "Indoor Cricket Net", 1500, 2200),
)


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def table(env):
    if env not in _tables:
        _tables[env] = boto3.resource("dynamodb").Table(os.environ[env])
    return _tables[env]


def scan(t):
    resp = t.scan()
    items = resp["Items"]
    while "LastEvaluatedKey" in resp:
        resp = t.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
        items.extend(resp["Items"])
    return items


def now():
    return datetime.now(PKT)


def check_admin(event):
    supplied = (event.get("headers") or {}).get("x-admin-token", "")
    if not hmac.compare_digest(supplied.encode(), os.environ["ADMIN_TOKEN"].encode()):
        raise ApiError(401, "Invalid or missing admin token")


def json_body(event):
    try:
        body = event.get("body") or ""
        if event.get("isBase64Encoded"):
            body = base64.b64decode(body).decode()
        data = json.loads(body)
    except ValueError:
        raise ApiError(400, "Body must be valid JSON")
    if not isinstance(data, dict):
        raise ApiError(400, "Body must be a JSON object")
    return data


def text(data, field, maximum=80):
    value = str(data.get(field, "")).strip()
    if not value or len(value) > maximum:
        raise ApiError(400, f"'{field}' is required (max {maximum} characters)")
    return value


def whole(value, label, low, high):
    raw = str(value).strip()
    if not re.fullmatch(r"[0-9]{1,6}", raw) or not low <= int(raw) <= high:
        raise ApiError(400, f"{label} must be a whole number from {low} to {high}")
    return int(raw)


def booking_day(value):
    try:
        day = date.fromisoformat(str(value))
    except ValueError:
        raise ApiError(400, "Date must look like 2027-01-31")
    today = now().date()
    if not today <= day <= today + timedelta(days=DAYS_AHEAD):
        raise ApiError(400, f"Book from today up to {DAYS_AHEAD} days ahead")
    return day


def has_started(day, hour):
    return datetime(day.year, day.month, day.day, hour, tzinfo=PKT) <= now()


def find_ground(ground_id):
    ground = table("GROUNDS_TABLE_NAME").get_item(Key={"id": ground_id}).get("Item")
    if not ground:
        raise ApiError(404, "Ground not found")
    return ground


def price_for(ground, hour):
    return int(ground["peakPrice"] if hour >= PEAK_FROM else ground["price"])


def condition_failed(exc):
    return getattr(exc, "response", {}).get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def find_booking(code):
    """A code is GROUND-YYYYMMDD-HH-SECRET, so it points straight at its slot."""
    match = re.fullmatch(r"([a-z0-9]+)-(\d{4})(\d{2})(\d{2})-(\d{2})-[0-9a-f]{8}", str(code).strip().lower())
    if match:
        ground, year, month, day, hour = match.groups()
        key = {"slot_id": f"{ground}#{year}-{month}-{day}#{hour}"}
        booking = table("BOOKINGS_TABLE_NAME").get_item(Key=key).get("Item")
        if booking and hmac.compare_digest(booking["code"], match.group(0)):
            return booking
    raise ApiError(404, "Booking not found. It may have been cancelled")


def cancel(booking):
    # Only delete if the hour still belongs to this booking.
    try:
        table("BOOKINGS_TABLE_NAME").delete_item(
            Key={"slot_id": booking["slot_id"]}, ConditionExpression="#c = :c",
            ExpressionAttributeNames={"#c": "code"}, ExpressionAttributeValues={":c": booking["code"]})
    except Exception as exc:
        if condition_failed(exc):
            raise ApiError(409, "Booking already changed. Refresh and try again")
        raise


def book(event):
    data = json_body(event)
    ground = find_ground(text(data, "groundId", 20))
    day = booking_day(data.get("date"))
    hour = whole(data.get("hour"), "Hour", HOURS.start, HOURS.stop - 1)
    if has_started(day, hour):
        raise ApiError(400, "That time has already passed")
    phone = text(data, "phone", 20)
    if not re.fullmatch(r"\+?[0-9][0-9 \-]{6,18}", phone):
        raise ApiError(400, "Enter a valid phone number")
    code = f"{ground['id']}-{day:%Y%m%d}-{hour:02d}-{secrets.token_hex(4)}"
    item = {"slot_id": f"{ground['id']}#{day.isoformat()}#{hour:02d}", "code": code,
            "ground": ground["name"], "date": day.isoformat(), "hour": hour,
            "price": price_for(ground, hour), "customer": text(data, "customer"),
            "phone": phone, "status": "Pending"}
    try:
        # DynamoDB rejects the write if the hour is taken, even if two people click at once.
        table("BOOKINGS_TABLE_NAME").put_item(Item=item, ConditionExpression="attribute_not_exists(slot_id)")
    except Exception as exc:
        if condition_failed(exc):
            raise ApiError(409, "Sorry, that hour was just booked")
        raise
    return respond(200, {"code": code.upper(), "price": item["price"]})


def slots(path):
    _, _, _, ground_id, day_text = path.split("/")
    ground, day = find_ground(ground_id), booking_day(day_text)
    taken = {b["slot_id"] for b in scan(table("BOOKINGS_TABLE_NAME"))}
    return respond(200, {"slots": [
        {"hour": h, "price": price_for(ground, h),
         "free": f"{ground_id}#{day.isoformat()}#{h:02d}" not in taken and not has_started(day, h)}
        for h in HOURS]})


def route(event, method, path):
    # Public routes
    if method == "GET" and path == "/api/grounds":
        today = now().date()
        return respond(200, {"grounds": sorted(scan(table("GROUNDS_TABLE_NAME")), key=lambda g: g["name"]),
                             "today": today.isoformat(),
                             "lastDay": (today + timedelta(days=DAYS_AHEAD)).isoformat()})
    if method == "GET" and re.fullmatch(r"/api/slots/[a-z0-9]+/[0-9-]+", path):
        return slots(path)
    if method == "POST" and path == "/api/bookings":
        return book(event)
    if method == "GET" and path.startswith("/api/booking/"):
        booking = find_booking(path.rsplit("/", 1)[1])
        # No name or phone: anyone holding the code can see this.
        return respond(200, {k: booking[k] for k in ("ground", "date", "hour", "price", "status")})
    if method == "POST" and path == "/api/cancel":
        booking = find_booking(text(json_body(event), "code", 40))
        if booking["status"] != "Pending":
            raise ApiError(409, "Confirmed bookings can only be cancelled by staff")
        cancel(booking)
        return respond(200, {"cancelled": True})

    # Staff routes: everything below needs the token
    check_admin(event)
    if method == "GET" and path == "/api/bookings":
        today = now().date().isoformat()
        rows = [b for b in scan(table("BOOKINGS_TABLE_NAME")) if b["date"] >= today]
        return respond(200, {"bookings": sorted(rows, key=lambda b: (b["date"], b["hour"], b["ground"]))})
    if method == "POST" and path == "/api/confirm":
        booking = find_booking(text(json_body(event), "code", 40))
        try:
            table("BOOKINGS_TABLE_NAME").put_item(
                Item={**booking, "status": "Confirmed"}, ConditionExpression="#c = :c",
                ExpressionAttributeNames={"#c": "code"}, ExpressionAttributeValues={":c": booking["code"]})
        except Exception as exc:
            if condition_failed(exc):
                raise ApiError(409, "Booking was cancelled")
            raise
        return respond(200, {"confirmed": True})
    if method == "POST" and path == "/api/remove-booking":
        cancel(find_booking(text(json_body(event), "code", 40)))
        return respond(200, {"cancelled": True})
    if method == "POST" and path == "/api/grounds":
        data = json_body(event)
        table("GROUNDS_TABLE_NAME").put_item(Item={
            "id": secrets.token_hex(4), "name": text(data, "name"),
            "price": whole(data.get("price"), "Day price", 1, 100000),
            "peakPrice": whole(data.get("peakPrice"), "Evening price", 1, 100000)})
        return respond(200, {"saved": True})
    if method == "POST" and path == "/api/grounds/sample":
        grounds = table("GROUNDS_TABLE_NAME")
        if scan(grounds):
            raise ApiError(409, "Grounds already exist")
        for ground_id, name, price, peak in SAMPLE_GROUNDS:
            grounds.put_item(Item={"id": ground_id, "name": name, "price": price, "peakPrice": peak})
        return respond(200, {"added": len(SAMPLE_GROUNDS)})
    if method == "DELETE" and path.startswith("/api/grounds/"):
        table("GROUNDS_TABLE_NAME").delete_item(Key={"id": path.rsplit("/", 1)[1]})
        return respond(200, {"deleted": True})
    raise ApiError(404, "Not found")


def _number(value):
    if isinstance(value, Decimal):  # DynamoDB returns numbers as Decimal
        return int(value)
    raise TypeError(f"Cannot serialise {type(value)}")


def respond(status, body, content_type="application/json"):
    return {
        "statusCode": status,
        "headers": {"Content-Type": content_type, "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff"},
        "body": body if isinstance(body, str) else json.dumps(body, default=_number),
    }


def lambda_handler(event, context):
    method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    path = event.get("rawPath", "/")
    # Booking codes act as passwords, so keep them out of the logs.
    logger.info("Request: %s %s", method, re.sub(r"(/api/booking/).*", r"\1***", path))
    try:
        if method == "GET" and path == "/":
            with open(os.path.join(os.path.dirname(__file__), "page.html"), encoding="utf-8") as f:
                return respond(200, f.read(), "text/html; charset=utf-8")
        if method == "GET" and path == "/api/session":
            check_admin(event)
            return respond(200, {"admin": True})
        return route(event, method, path)
    except ApiError as exc:
        return respond(exc.status, {"error": str(exc)})
