# HotelStay: Hotel Room Booking and Billing

HotelStay is a command-line Python project for checking room availability, creating and cancelling reservations, and producing checkout bills. It stores bookings in a local SQLite database, so data remains available when the program is restarted.

## Requirements

- Python 3.10 or newer
- No third-party packages

## Run

Open a terminal in this folder and run:

```text
python hotelstay.py
```

On Windows, this also works when the Python launcher is installed:

```text
py hotelstay.py
```

The first run creates `hotelstay.db` beside the program and adds five sample rooms. To keep the database somewhere else, provide a path:

```text
python hotelstay.py --database data/hotelstay.db
```

## Included features

- Availability search for a check-in and checkout date range
- Overlap prevention for active bookings of the same physical room
- Room capacity and date validation
- Three sample room types: Standard, Deluxe, and Suite
- Optional breakfast, airport pickup, and laundry services
- Booking list, cancellation, and checkout bill generation
- SQLite persistence using Python's standard library

Dates use `YYYY-MM-DD`. The checkout date is not occupied, so another guest may check in on that date. Rates are sample INR amounts for this educational project. The bill does not add tax.

## Sample room and service rates

| Item | Rate |
| --- | ---: |
| Standard room | INR 2,000 per night |
| Deluxe room | INR 3,500 per night |
| Suite | INR 5,500 per night |
| Breakfast | INR 350 per night |
| Airport pickup | INR 1,200 per stay |
| Laundry | INR 100 per item |

The sample room list and prices are near the top of `hotelstay.py` in `ROOMS` and `SERVICES`.

## Files

- `hotelstay.py` — application and SQLite data handling
- `README.md` — run instructions and project overview
- `PROJECT_REPORT.docx` — project report

The database file is created at runtime and is excluded from the source archive.
