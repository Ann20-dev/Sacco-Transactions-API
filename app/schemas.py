from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

# Mock data only: no card numbers, bank accounts or M-Pesa credentials are stored.
Amount = Annotated[Decimal, Field(gt=0, le=Decimal("1000000"), decimal_places=2)]


class MemberCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    phone: str = Field(pattern=r"^\+?[0-9]{9,15}$", examples=["+254700000001"])


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    member_number: str
    full_name: str
    phone: str
    balance: Decimal
    created_at: datetime


class AmountIn(BaseModel):
    amount: Amount


class TransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    member_id: int
    type: str
    amount: Decimal
    balance_after: Decimal
    created_at: datetime


class BalanceOut(BaseModel):
    member_id: int
    member_number: str
    balance: Decimal
