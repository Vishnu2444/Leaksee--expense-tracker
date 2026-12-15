"""
Leaksee — Recurring Subscription Service.

Manages recurring expenses/subscriptions (rent, broadband, OTT, SIP, utilities):
- CRUD operations with integer-paise amount validation
- Calendar-safe due date advancement (WEEKLY, MONTHLY, QUARTERLY, YEARLY)
- Manual "Log Payment Now" & automatic due-date processing
- Monthly equivalent recurring burn calculations
"""

from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, timedelta
from typing import List, Optional

from sqlalchemy.orm import joinedload

from database.database import get_session
from database.models import (
    Category,
    RecurringSubscription,
    Subcategory,
    SubscriptionFrequency,
    Transaction,
    TransactionType,
    utcnow,
)
from utils.validators import amount_to_paise, validate_amount_string, validate_description

logger = logging.getLogger(__name__)


def advance_due_date(current_date: date, frequency: SubscriptionFrequency) -> date:
    """Return the next due date after ``current_date`` for ``frequency``."""
    if frequency == SubscriptionFrequency.WEEKLY:
        return current_date + timedelta(days=7)

    months_to_add = 1
    if frequency == SubscriptionFrequency.QUARTERLY:
        months_to_add = 3
    elif frequency == SubscriptionFrequency.YEARLY:
        months_to_add = 12

    total_months = (current_date.month - 1) + months_to_add
    target_year = current_date.year + total_months // 12
    target_month = (total_months % 12) + 1
    last_day = calendar.monthrange(target_year, target_month)[1]
    target_day = min(current_date.day, last_day)
    return date(target_year, target_month, target_day)


def monthly_equivalent_paise(amount_paise: int, frequency: SubscriptionFrequency) -> int:
    """Convert a recurring amount to its approximate monthly paise equivalent."""
    if frequency == SubscriptionFrequency.WEEKLY:
        return int(round(amount_paise * 52 / 12))
    if frequency == SubscriptionFrequency.QUARTERLY:
        return int(round(amount_paise / 3))
    if frequency == SubscriptionFrequency.YEARLY:
        return int(round(amount_paise / 12))
    return amount_paise


class SubscriptionService:
    """Service for recurring subscription management and payment logging."""

    def create_subscription(
        self,
        user_id: int,
        name: str,
        amount_str: str,
        frequency: str = "MONTHLY",
        next_due_date: Optional[date] = None,
        category_id: Optional[int] = None,
        subcategory_id: Optional[int] = None,
        transaction_type: str = "EXPENSE",
        auto_log: bool = True,
        notes: Optional[str] = None,
        currency: str = "INR",
    ) -> RecurringSubscription:
        clean_name = (name or "").strip()
        if not clean_name:
            raise ValueError("Subscription name is required.")
        if len(clean_name) > 100:
            raise ValueError("Subscription name must be 100 characters or fewer.")

        freq = SubscriptionFrequency(frequency.strip().upper())
        txn_type = TransactionType(transaction_type.strip().upper())
        amount_decimal = validate_amount_string(amount_str, currency)
        amount_paise = amount_to_paise(amount_decimal, currency)
        clean_notes = validate_description(notes, max_length=500)
        due = next_due_date or date.today()

        with get_session() as session:
            if category_id is not None:
                cat = session.get(Category, category_id)
                if cat is None or cat.user_id != user_id:
                    raise ValueError("Selected category not found.")
            if subcategory_id is not None:
                sub = session.get(Subcategory, subcategory_id)
                if sub is None or (category_id is not None and sub.category_id != category_id):
                    raise ValueError("Selected subcategory does not belong to category.")

            sub_row = RecurringSubscription(
                user_id=user_id,
                name=clean_name,
                amount_paise=amount_paise,
                transaction_type=txn_type,
                frequency=freq,
                next_due_date=due,
                category_id=category_id,
                subcategory_id=subcategory_id,
                auto_log=bool(auto_log),
                is_active=True,
                notes=clean_notes,
            )
            session.add(sub_row)
            session.commit()
            session.refresh(sub_row)
            # Touch relationships before expunge
            _ = sub_row.category
            _ = sub_row.subcategory
            session.expunge(sub_row)
            return sub_row

    def list_subscriptions(
        self,
        user_id: int,
        active_only: bool = False,
    ) -> List[RecurringSubscription]:
        with get_session() as session:
            q = (
                session.query(RecurringSubscription)
                .options(
                    joinedload(RecurringSubscription.category),
                    joinedload(RecurringSubscription.subcategory),
                )
                .filter(RecurringSubscription.user_id == user_id)
            )
            if active_only:
                q = q.filter(RecurringSubscription.is_active == True)  # noqa: E712
            rows = q.order_by(
                RecurringSubscription.is_active.desc(),
                RecurringSubscription.next_due_date.asc(),
                RecurringSubscription.id.desc(),
            ).all()
            for r in rows:
                session.expunge(r)
            return rows

    def update_subscription(
        self,
        subscription_id: int,
        user_id: int,
        name: Optional[str] = None,
        amount_str: Optional[str] = None,
        frequency: Optional[str] = None,
        next_due_date: Optional[date] = None,
        category_id: Optional[int] = None,
        subcategory_id: Optional[int] = None,
        auto_log: Optional[bool] = None,
        is_active: Optional[bool] = None,
        notes: Optional[str] = None,
        currency: str = "INR",
        clear_subcategory: bool = False,
    ) -> RecurringSubscription:
        with get_session() as session:
            sub_row = session.get(RecurringSubscription, subscription_id)
            if sub_row is None or sub_row.user_id != user_id:
                raise ValueError("Subscription not found.")

            if name is not None:
                clean_name = name.strip()
                if not clean_name:
                    raise ValueError("Subscription name cannot be empty.")
                sub_row.name = clean_name[:100]
            if amount_str is not None:
                amount_decimal = validate_amount_string(amount_str, currency)
                sub_row.amount_paise = amount_to_paise(amount_decimal, currency)
            if frequency is not None:
                sub_row.frequency = SubscriptionFrequency(frequency.strip().upper())
            if next_due_date is not None:
                sub_row.next_due_date = next_due_date
            if category_id is not None:
                cat = session.get(Category, category_id)
                if cat is None or cat.user_id != user_id:
                    raise ValueError("Selected category not found.")
                sub_row.category_id = category_id
            if clear_subcategory:
                sub_row.subcategory_id = None
            elif subcategory_id is not None:
                sub_row.subcategory_id = subcategory_id
            if auto_log is not None:
                sub_row.auto_log = bool(auto_log)
            if is_active is not None:
                sub_row.is_active = bool(is_active)
            if notes is not None:
                sub_row.notes = validate_description(notes, max_length=500)

            session.commit()
            session.refresh(sub_row)
            _ = sub_row.category
            _ = sub_row.subcategory
            session.expunge(sub_row)
            return sub_row

    def toggle_active(self, subscription_id: int, user_id: int) -> RecurringSubscription:
        with get_session() as session:
            sub_row = session.get(RecurringSubscription, subscription_id)
            if sub_row is None or sub_row.user_id != user_id:
                raise ValueError("Subscription not found.")
            sub_row.is_active = not sub_row.is_active
            session.commit()
            session.refresh(sub_row)
            _ = sub_row.category
            _ = sub_row.subcategory
            session.expunge(sub_row)
            return sub_row

    def delete_subscription(self, subscription_id: int, user_id: int) -> None:
        with get_session() as session:
            sub_row = session.get(RecurringSubscription, subscription_id)
            if sub_row is None or sub_row.user_id != user_id:
                raise ValueError("Subscription not found.")
            session.delete(sub_row)
            session.commit()

    def calculate_monthly_burn_paise(self, user_id: int) -> int:
        subs = self.list_subscriptions(user_id=user_id, active_only=True)
        return sum(
            monthly_equivalent_paise(s.amount_paise, s.frequency)
            for s in subs
            if s.transaction_type == TransactionType.EXPENSE
        )

    def log_subscription_payment(
        self,
        subscription_id: int,
        user_id: int,
        txn_date: Optional[date] = None,
    ) -> Transaction:
        """Create a Transaction for this subscription and advance its next_due_date."""
        log_date = txn_date or date.today()
        with get_session() as session:
            sub_row = session.get(RecurringSubscription, subscription_id)
            if sub_row is None or sub_row.user_id != user_id:
                raise ValueError("Subscription not found.")

            txn = Transaction(
                user_id=user_id,
                transaction_type=sub_row.transaction_type,
                amount_paise=sub_row.amount_paise,
                transaction_date=log_date,
                category_id=sub_row.category_id,
                subcategory_id=sub_row.subcategory_id,
                description=f"{sub_row.name} (Recurring)",
                notes=sub_row.notes or f"Logged from subscription ({sub_row.frequency.value.title()})",
            )
            session.add(txn)
            sub_row.last_logged_at = utcnow()
            sub_row.next_due_date = advance_due_date(sub_row.next_due_date, sub_row.frequency)
            session.commit()
            session.refresh(txn)
            session.expunge(txn)
            return txn

    def process_due_subscriptions(
        self,
        user_id: int,
        as_of_date: Optional[date] = None,
    ) -> List[Transaction]:
        """Auto-log any active auto_log subscriptions whose next_due_date <= as_of_date."""
        cutoff = as_of_date or date.today()
        created_txns: List[Transaction] = []

        with get_session() as session:
            due_subs = (
                session.query(RecurringSubscription)
                .filter(RecurringSubscription.user_id == user_id)
                .filter(RecurringSubscription.is_active == True)  # noqa: E712
                .filter(RecurringSubscription.auto_log == True)  # noqa: E712
                .filter(RecurringSubscription.next_due_date <= cutoff)
                .all()
            )
            for sub_row in due_subs:
                cycles = 0
                while sub_row.next_due_date <= cutoff and cycles < 24:
                    txn = Transaction(
                        user_id=user_id,
                        transaction_type=sub_row.transaction_type,
                        amount_paise=sub_row.amount_paise,
                        transaction_date=sub_row.next_due_date,
                        category_id=sub_row.category_id,
                        subcategory_id=sub_row.subcategory_id,
                        description=f"{sub_row.name} (Auto-Recurring)",
                        notes=sub_row.notes or f"Auto-logged ({sub_row.frequency.value.title()})",
                    )
                    session.add(txn)
                    created_txns.append(txn)
                    sub_row.last_logged_at = utcnow()
                    sub_row.next_due_date = advance_due_date(sub_row.next_due_date, sub_row.frequency)
                    cycles += 1
            if created_txns:
                session.commit()
                for txn in created_txns:
                    session.refresh(txn)
                    session.expunge(txn)

        return created_txns
