from datetime import date, datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class WatchCreate(BaseModel):
    origin: str = Field(pattern=r"^[A-Za-z]{3}$", examples=["DEL"])
    dest: str = Field(pattern=r"^[A-Za-z]{3}$", examples=["BOM"])
    depart_date: date
    return_date: Optional[date] = None
    cabin: Literal["economy", "premium_economy", "business", "first"] = "economy"
    adults: int = Field(1, ge=1, le=9)
    max_stops: Optional[int] = Field(None, ge=0, le=2, description="0 = direct flights only; omit for any")
    contact: str = Field(pattern=r"^(tg:-?\d{1,20}|console:\S{1,100})$", examples=["tg:123456789"])
    rule_type: Literal["below", "drop_pct"]
    threshold: int = Field(gt=0, description="minor units (paise) for 'below', percent for 'drop_pct'")
    currency: str = Field("INR", pattern=r"^[A-Za-z]{3}$")

    @field_validator("origin", "dest", "currency")
    @classmethod
    def upper(cls, v: str) -> str:
        return v.upper()

    @model_validator(mode="after")
    def check(self) -> "WatchCreate":
        if self.origin == self.dest:
            raise ValueError("origin and dest must differ")
        if self.depart_date < date.today():
            raise ValueError("depart_date is in the past")
        if self.return_date and self.return_date < self.depart_date:
            raise ValueError("return_date is before depart_date")
        if self.rule_type == "drop_pct" and self.threshold >= 100:
            raise ValueError("drop_pct threshold must be below 100")
        return self


class WatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    route_query_id: int
    contact: str
    rule_type: str
    threshold: int
    currency: str
    active: bool


class PricePointOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    price_minor: int
    currency: str
    airline: str
    stops: int
    fetched_at: datetime
