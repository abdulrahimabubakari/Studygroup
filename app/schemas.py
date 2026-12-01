from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
RoomName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
Pin = Annotated[str, StringConstraints(pattern=r"^\d{4,8}$")]


class CreateRoomIn(BaseModel):
    room_name: RoomName
    display_name: Name
    pin: Pin


class JoinIn(BaseModel):
    code: Code
    display_name: Name
    pin: Pin


class ReclaimIn(JoinIn):
    pass


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    display_name: str
    is_creator: bool


class RoomOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    code: str


class SessionOut(BaseModel):
    token: str
    room: RoomOut
    member: MemberOut


class MeOut(BaseModel):
    room: RoomOut
    member: MemberOut
    members: list[MemberOut]
    max_members: int
