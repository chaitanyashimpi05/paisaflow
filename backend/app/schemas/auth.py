"""What the auth endpoints accept and return.

extra="forbid": unknown fields are rejected. A client can't sneak in {"role": "admin"} (mass assignment).
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

Name = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100, pattern=r"^[^\x00-\x1f\x7f]+$"),
]
# Max 128 stops someone sending a 10 MB "password" to burn our CPU. Not stripped: spaces are allowed in passwords.
NewPassword = Annotated[str, Field(min_length=8, max_length=128)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignupRequest(_Strict):
    name: Name
    email: EmailStr
    password: NewPassword

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, v: str) -> str:
        return v.lower()


class LoginRequest(_Strict):
    email: EmailStr
    password: Annotated[str, Field(min_length=1, max_length=128)]

    @field_validator("email")
    @classmethod
    def lowercase_email(cls, v: str) -> str:
        return v.lower()


class UserOut(BaseModel):
    id: int
    name: str
    email: str
    role: Literal["user", "admin"]


class CsrfOut(BaseModel):
    csrf_token: str
