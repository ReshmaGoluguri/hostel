"""HotelStay: a small, file-based hotel booking and billing application."""

from __future__ import annotations

import argparse
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional, Tuple


ROOMS = (
    ("S101", "Standard", 2000, 2),
    ("S102", "Standard", 2000, 2),
    ("D201", "Deluxe", 3500, 3),
    ("D202", "Deluxe", 3500, 3),
    ("U301", "Suite", 5500, 4),
)

SERVICES = {
    "breakfast": ("Breakfast", 350, "per night"),
    "airport_pickup": ("Airport pickup", 1200, "per stay"),
    "laundry": ("Laundry", 100, "per item"),
}


class HotelStayError(Exception):
    """Expected error that can be shown clearly to a user."""


def parse_stay_dates(check_in_text: str, check_out_text: str) -> Tuple[date, date]:
    """Parse and validate ISO dates; checkout is the first day not occupied."""
    check_in_text = check_in_text.strip()
    check_out_text = check_out_text.strip()
    if any(
        len(value) != 10 or value[4] != "-" or value[7] != "-"
        for value in (check_in_text, check_out_text)
    ):
        raise HotelStayError("Enter dates in YYYY-MM-DD format, for example 2026-12-15.")
    try:
        check_in = date.fromisoformat(check_in_text)
        check_out = date.fromisoformat(check_out_text)
    except ValueError as exc:
        raise HotelStayError("Enter dates in YYYY-MM-DD format, for example 2026-12-15.") from exc

    if check_in < date.today():
        raise HotelStayError("Check-in cannot be in the past.")
    if check_out <= check_in:
        raise HotelStayError("Checkout must be later than check-in.")
    return check_in, check_out


def validate_phone(phone: str) -> str:
    cleaned = phone.strip()
    digits = "".join(character for character in cleaned if character.isdigit())
    if len(digits) < 7 or len(digits) > 15 or any(
        character not in "+- ()0123456789" for character in cleaned
    ):
        raise HotelStayError("Enter a phone number containing 7 to 15 digits.")
    return cleaned


class HotelStay:
    """SQLite-backed booking, availability, cancellation, and billing logic."""

    def __init__(self, database_path: Path | str):
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize_database()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def initialize_database(self) -> None:
        with closing(self.connect()) as connection:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS rooms (
                        room_number TEXT PRIMARY KEY,
                        room_type TEXT NOT NULL,
                        nightly_rate INTEGER NOT NULL CHECK (nightly_rate >= 0),
                        capacity INTEGER NOT NULL CHECK (capacity > 0)
                    );
                    CREATE TABLE IF NOT EXISTS bookings (
                        booking_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        guest_name TEXT NOT NULL,
                        phone TEXT NOT NULL,
                        guests INTEGER NOT NULL CHECK (guests > 0),
                        room_number TEXT NOT NULL REFERENCES rooms(room_number),
                        check_in TEXT NOT NULL,
                        check_out TEXT NOT NULL,
                        status TEXT NOT NULL DEFAULT 'Booked'
                            CHECK (status IN ('Booked', 'Checked out', 'Cancelled')),
                        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        CHECK (check_out > check_in)
                    );
                    CREATE TABLE IF NOT EXISTS booking_services (
                        service_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        booking_id INTEGER NOT NULL REFERENCES bookings(booking_id),
                        service_code TEXT NOT NULL,
                        service_name TEXT NOT NULL,
                        quantity INTEGER NOT NULL CHECK (quantity > 0),
                        unit_price INTEGER NOT NULL CHECK (unit_price >= 0),
                        billing_unit TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS idx_bookings_room_dates
                        ON bookings(room_number, check_in, check_out, status);
                    """
                )
                connection.executemany(
                    "INSERT OR IGNORE INTO rooms(room_number, room_type, nightly_rate, capacity) "
                    "VALUES (?, ?, ?, ?)",
                    ROOMS,
                )

    def available_rooms(self, check_in: date, check_out: date) -> List[sqlite3.Row]:
        with closing(self.connect()) as connection:
            return connection.execute(
                """
                SELECT r.room_number, r.room_type, r.nightly_rate, r.capacity
                FROM rooms AS r
                WHERE NOT EXISTS (
                    SELECT 1 FROM bookings AS b
                    WHERE b.room_number = r.room_number
                      AND b.status != 'Cancelled'
                      AND b.check_in < ?
                      AND b.check_out > ?
                )
                ORDER BY r.nightly_rate, r.room_number
                """,
                (check_out.isoformat(), check_in.isoformat()),
            ).fetchall()

    def reserve(
        self,
        guest_name: str,
        phone: str,
        guests: int,
        room_number: str,
        check_in: date,
        check_out: date,
        service_quantities: Dict[str, int],
    ) -> int:
        guest_name = guest_name.strip()
        if not guest_name or len(guest_name) > 80:
            raise HotelStayError("Guest name must contain 1 to 80 characters.")
        phone = validate_phone(phone)
        if guests < 1:
            raise HotelStayError("At least one guest is required.")
        if check_in < date.today() or check_out <= check_in:
            raise HotelStayError("The requested date range is not valid.")
        if any(code not in SERVICES for code in service_quantities):
            raise HotelStayError("An unknown optional service was selected.")
        if any(quantity < 0 for quantity in service_quantities.values()):
            raise HotelStayError("Service quantities cannot be negative.")

        with closing(self.connect()) as connection:
            try:
                # Serialize availability check and insert to avoid double-booking
                # when two program instances try to reserve the same room.
                connection.execute("BEGIN IMMEDIATE")
                room = connection.execute(
                    "SELECT capacity FROM rooms WHERE room_number = ?", (room_number.upper(),)
                ).fetchone()
                if room is None:
                    raise HotelStayError("That room number does not exist.")
                if guests > room["capacity"]:
                    raise HotelStayError(f"This room can hold at most {room['capacity']} guests.")
                overlap = connection.execute(
                    """
                    SELECT 1 FROM bookings
                    WHERE room_number = ? AND status != 'Cancelled'
                      AND check_in < ? AND check_out > ?
                    LIMIT 1
                    """,
                    (room_number.upper(), check_out.isoformat(), check_in.isoformat()),
                ).fetchone()
                if overlap:
                    raise HotelStayError("This room was just booked for an overlapping date range.")

                cursor = connection.execute(
                    """
                    INSERT INTO bookings(guest_name, phone, guests, room_number, check_in, check_out)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (guest_name, phone, guests, room_number.upper(), check_in.isoformat(), check_out.isoformat()),
                )
                booking_id = int(cursor.lastrowid)
                for code, quantity in service_quantities.items():
                    if quantity == 0:
                        continue
                    name, unit_price, billing_unit = SERVICES[code]
                    connection.execute(
                        """
                        INSERT INTO booking_services
                            (booking_id, service_code, service_name, quantity, unit_price, billing_unit)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (booking_id, code, name, quantity, unit_price, billing_unit),
                    )
                connection.commit()
                return booking_id
            except Exception:
                connection.rollback()
                raise

    def get_booking(self, booking_id: int) -> Optional[sqlite3.Row]:
        with closing(self.connect()) as connection:
            return connection.execute(
                """
                SELECT b.*, r.room_type, r.nightly_rate
                FROM bookings AS b JOIN rooms AS r USING(room_number)
                WHERE b.booking_id = ?
                """,
                (booking_id,),
            ).fetchone()

    def list_bookings(self) -> List[sqlite3.Row]:
        with closing(self.connect()) as connection:
            return connection.execute(
                "SELECT booking_id, guest_name, room_number, check_in, check_out, status "
                "FROM bookings ORDER BY booking_id DESC"
            ).fetchall()

    def get_bill(self, booking_id: int) -> Dict[str, object]:
        booking = self.get_booking(booking_id)
        if booking is None:
            raise HotelStayError("No booking was found with that ID.")
        check_in = date.fromisoformat(booking["check_in"])
        check_out = date.fromisoformat(booking["check_out"])
        nights = (check_out - check_in).days
        lines = [
            {
                "description": f"{booking['room_type']} room {booking['room_number']} ({nights} nights)",
                "quantity": nights,
                "unit_price": booking["nightly_rate"],
                "amount": nights * booking["nightly_rate"],
            }
        ]
        with closing(self.connect()) as connection:
            services = connection.execute(
                "SELECT service_name, quantity, unit_price, billing_unit "
                "FROM booking_services WHERE booking_id = ? ORDER BY service_id",
                (booking_id,),
            ).fetchall()
        for service in services:
            multiplier = nights if service["billing_unit"] == "per night" else 1
            amount = service["quantity"] * service["unit_price"] * multiplier
            lines.append(
                {
                    "description": f"{service['service_name']} ({service['billing_unit']})",
                    "quantity": service["quantity"] * multiplier,
                    "unit_price": service["unit_price"],
                    "amount": amount,
                }
            )
        return {
            "booking": booking,
            "nights": nights,
            "lines": lines,
            "total": sum(line["amount"] for line in lines),
        }

    def checkout(self, booking_id: int) -> Dict[str, object]:
        bill = self.get_bill(booking_id)
        booking = bill["booking"]
        if booking["status"] == "Cancelled":
            raise HotelStayError("A cancelled booking cannot be checked out.")
        if booking["status"] == "Booked":
            with closing(self.connect()) as connection:
                with connection:
                    connection.execute(
                        "UPDATE bookings SET status = 'Checked out' "
                        "WHERE booking_id = ? AND status = 'Booked'",
                        (booking_id,),
                    )
        return bill

    def cancel(self, booking_id: int) -> None:
        with closing(self.connect()) as connection:
            with connection:
                cursor = connection.execute(
                    "UPDATE bookings SET status = 'Cancelled' "
                    "WHERE booking_id = ? AND status = 'Booked'",
                    (booking_id,),
                )
                if cursor.rowcount == 0:
                    exists = connection.execute(
                        "SELECT status FROM bookings WHERE booking_id = ?", (booking_id,)
                    ).fetchone()
                    if exists is None:
                        raise HotelStayError("No booking was found with that ID.")
                    raise HotelStayError(f"A booking with status '{exists['status']}' cannot be cancelled.")


def money(amount: int) -> str:
    return f"INR {amount:,.0f}"


def prompt_int(label: str, minimum: int = 1) -> int:
    while True:
        raw = input(label).strip()
        try:
            value = int(raw)
            if value < minimum:
                raise ValueError
            return value
        except ValueError:
            print(f"Enter a whole number of at least {minimum}.")


def prompt_yes_no(label: str) -> bool:
    while True:
        answer = input(label + " (y/n): ").strip().lower()
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("Please enter y or n.")


def prompt_stay_dates() -> Tuple[date, date]:
    while True:
        try:
            return parse_stay_dates(input("Check-in date (YYYY-MM-DD): "), input("Checkout date (YYYY-MM-DD): "))
        except HotelStayError as exc:
            print(f"Invalid dates: {exc}")


def print_rooms(rooms: List[sqlite3.Row]) -> None:
    if not rooms:
        print("No rooms are available for those dates.")
        return
    print("\nAvailable rooms")
    print("Room   Type       Rate/night   Capacity")
    print("-" * 43)
    for room in rooms:
        print(
            f"{room['room_number']:<6} {room['room_type']:<10} "
            f"{money(room['nightly_rate']):<12} {room['capacity']}"
        )


def show_bill(bill: Dict[str, object]) -> None:
    booking = bill["booking"]
    print("\n" + "=" * 58)
    print("HOTELSTAY CHECKOUT BILL".center(58))
    print("=" * 58)
    print(f"Booking ID : HS-{booking['booking_id']:05d}")
    print(f"Guest      : {booking['guest_name']} ({booking['guests']} guest(s))")
    print(f"Room       : {booking['room_number']} - {booking['room_type']}")
    print(f"Stay       : {booking['check_in']} to {booking['check_out']} ({bill['nights']} nights)")
    print("-" * 68)
    print(f"{'CHARGE':<32} {'QTY':>5} {'RATE':>13} {'AMOUNT':>14}")
    print("-" * 68)
    for line in bill["lines"]:
        print(
            f"{line['description'][:32]:<32} {line['quantity']:>5} "
            f"{money(line['unit_price']):>13} {money(line['amount']):>14}"
        )
    print("-" * 68)
    print(f"{'TOTAL DUE':>52} {money(bill['total']):>14}")
    print("=" * 68)
    print("Tax is not included in this educational project bill.")


def book_room(app: HotelStay) -> None:
    name = input("Guest full name: ").strip()
    phone = input("Contact phone: ").strip()
    try:
        phone = validate_phone(phone)
    except HotelStayError as exc:
        print(f"Invalid phone: {exc}")
        return
    guests = prompt_int("Number of guests: ")
    check_in, check_out = prompt_stay_dates()
    rooms = app.available_rooms(check_in, check_out)
    print_rooms(rooms)
    if not rooms:
        return
    available_numbers = {room["room_number"] for room in rooms}
    room_number = input("Choose a room number: ").strip().upper()
    if room_number not in available_numbers:
        print("That room is not in the available list.")
        return

    service_quantities = {}
    print("\nOptional services: breakfast INR 350/night; airport pickup INR 1,200/stay; laundry INR 100/item.")
    if prompt_yes_no("Add breakfast"):
        service_quantities["breakfast"] = 1
    if prompt_yes_no("Add airport pickup"):
        service_quantities["airport_pickup"] = 1
    if prompt_yes_no("Add laundry"):
        service_quantities["laundry"] = prompt_int("Number of laundry items: ")

    try:
        booking_id = app.reserve(
            name, phone, guests, room_number, check_in, check_out, service_quantities
        )
        bill = app.get_bill(booking_id)
        print(f"\nBooking created: HS-{booking_id:05d}")
        print(f"Estimated total: {money(bill['total'])}")
    except HotelStayError as exc:
        print(f"Booking could not be completed: {exc}")


def show_bookings(app: HotelStay) -> None:
    bookings = app.list_bookings()
    if not bookings:
        print("There are no bookings yet.")
        return
    print("\nBooking ID   Guest                  Room   Check-in    Checkout    Status")
    print("-" * 82)
    for booking in bookings:
        print(
            f"HS-{booking['booking_id']:05d}    {booking['guest_name'][:21]:<21} "
            f"{booking['room_number']:<6} {booking['check_in']:<11} "
            f"{booking['check_out']:<11} {booking['status']}"
        )


def run_cli(database_path: Path) -> None:
    app = HotelStay(database_path)
    print("HotelStay | Hotel Room Booking and Billing")
    while True:
        print("\n1. Check room availability")
        print("2. Book a room")
        print("3. View bookings")
        print("4. Checkout and print bill")
        print("5. Cancel a booking")
        print("6. Exit")
        choice = input("Select an option (1-6): ").strip()
        try:
            if choice == "1":
                check_in, check_out = prompt_stay_dates()
                print_rooms(app.available_rooms(check_in, check_out))
            elif choice == "2":
                book_room(app)
            elif choice == "3":
                show_bookings(app)
            elif choice == "4":
                booking_id = prompt_int("Booking number (the digits after HS-): ")
                show_bill(app.checkout(booking_id))
            elif choice == "5":
                booking_id = prompt_int("Booking number to cancel: ")
                app.cancel(booking_id)
                print(f"Booking HS-{booking_id:05d} cancelled.")
            elif choice == "6":
                print("Thank you for using HotelStay.")
                return
            else:
                print("Choose a number from 1 to 6.")
        except HotelStayError as exc:
            print(f"Unable to complete that action: {exc}")
        except sqlite3.Error as exc:
            print(f"A database error occurred: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="HotelStay room booking and billing system")
    parser.add_argument(
        "--database",
        type=Path,
        default=Path(__file__).resolve().with_name("hotelstay.db"),
        help="SQLite database file (default: hotelstay.db beside this program)",
    )
    arguments = parser.parse_args()
    try:
        run_cli(arguments.database)
    except (OSError, sqlite3.Error) as exc:
        print(f"HotelStay could not start: {exc}")


if __name__ == "__main__":
    main()
