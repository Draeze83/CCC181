"""Which tickets this browser or API client created, kept in the signed session cookie.

Ticket ids are sequential, so only the creator may leave a ticket.
"""
from flask import session


def owns_ticket(ticket_id):
    return ticket_id in session.get("tickets", [])


def remember_ticket(ticket_id):
    # Reassign the list: Flask only saves the session when a key is set
    if not owns_ticket(ticket_id):
        session["tickets"] = session.get("tickets", []) + [ticket_id]
