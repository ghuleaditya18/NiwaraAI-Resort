from decimal import Decimal

from pydantic import BaseModel, Field, field_validator

from app.models.entities import PaymentMethod


class DiningSessionCreate(BaseModel):
    table_id: int = Field(gt=0)
    customer_id: int = Field(gt=0)
    guest_count: int = Field(default=1, ge=1)
    notes: str | None = None

    @field_validator("notes")
    @classmethod
    def clean_notes(cls, value: str | None) -> str | None:
        return value.strip() or None if value else None


class DiningSessionBillRequest(BaseModel):
    gst_rate: Decimal = Field(ge=0, le=100, max_digits=5, decimal_places=2)


class DiningSessionPaymentRequest(BaseModel):
    payment_method: PaymentMethod
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    gst_rate: Decimal = Field(default=Decimal("8.00"), ge=0, le=100, max_digits=5, decimal_places=2)
    reference_number: str | None = Field(default=None, max_length=100)
    client_request_id: str = Field(min_length=8, max_length=64)

    @field_validator("reference_number")
    @classmethod
    def clean_reference_number(cls, value: str | None) -> str | None:
        return value.strip() or None if value else None
