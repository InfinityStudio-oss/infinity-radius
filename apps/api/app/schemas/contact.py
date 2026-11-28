"""Public website contact-form shapes (POST /api/v1/public/contact)."""

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class ContactInquiryRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    business: str | None = Field(default=None, max_length=160)
    phone: str | None = Field(default=None, max_length=32)
    business_type: str | None = Field(default=None, max_length=80)
    message: str = Field(min_length=10, max_length=5000)
    # Honeypot: rendered off-screen and never filled by a person. Bots that
    # fill every input trip it; the request is accepted but not delivered.
    website: str | None = Field(default=None, max_length=200)


class ContactInquiryResult(BaseModel):
    received: bool = True
