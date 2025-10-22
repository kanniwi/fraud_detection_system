# app/schemas.py
from pydantic import BaseModel, Field, field_validator
from typing import Optional, Annotated
from datetime import datetime
from decimal import Decimal
from pydantic.types import StringConstraints

# Для Pydantic v2
class TransactionIn(BaseModel):
    external_id: Optional[str] = Field(None, max_length=255)
    amount: Decimal = Field(gt=0, max_digits=18, decimal_places=2)
    currency: str = Field("EUR", min_length=3, max_length=8)
    from_account: str = Field(..., min_length=1, max_length=255)
    to_account: str = Field(..., min_length=1, max_length=255)
    type: str = Field(..., min_length=1, max_length=50)
    timestamp: datetime

class TransactionOut(BaseModel):
    transaction_id: str
    correlation_id: str
    job_id: str