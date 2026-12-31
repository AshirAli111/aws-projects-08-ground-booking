# Ground Booking (AWS serverless)

Hourly booking for an indoor futsal / cricket ground ("Night Pitch").

CDK v2 / TypeScript infrastructure, Python 3.12 Lambda (`lambdas/booking.py`, UI in `lambdas/page.html`).

Browser -> Lambda Function URL -> Lambda -> DynamoDB (2 tables)

## Features

- Hourly slots 8 am to midnight, up to 14 days ahead, separate evening price
- No double booking: a conditional DynamoDB write lets only one person take an hour
- Customers check or cancel with a booking code
- Staff confirm or cancel bookings and manage grounds

## Try it on your computer (no AWS needed)

```bash
python local/server.py
```

Open http://localhost:8000, unlock Staff with `local-admin-token`, then click **Load sample grounds**.
Data is lost when you stop the server.

## Routes

- Public: `GET /api/grounds`, `GET /api/slots/{ground}/{date}`, `POST /api/bookings`,
  `GET /api/booking/{code}`, `POST /api/cancel`
- Staff (header `x-admin-token`): `GET /api/session`, `GET /api/bookings`, `POST /api/confirm`,
  `POST /api/remove-booking`, `POST /api/grounds`, `POST /api/grounds/sample`, `DELETE /api/grounds/{id}`

## Test and deploy

Needs Node.js, Python 3.12 and, to deploy, configured AWS credentials.

```bash
npm install
npm run build
npm test
npm run test:lambda
npx cdk bootstrap -c adminToken=<your-secret>   # first time only
npx cdk deploy ground-booking-stack -c adminToken=<your-secret>
```

The token must be at least 12 characters. The deploy prints `AppUrl`.

## Before using it for real

- No online payment, rate limit or phone verification, so someone could fill the day with fake bookings.
- Times are Pakistan time. Change `PKT`, `HOURS`, `PEAK_FROM` in `booking.py` if needed.
- The name, grounds and prices are placeholders.
- Slot and staff lists read the whole bookings table. Add an index or expiry once it grows large.
