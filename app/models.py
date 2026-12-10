from typing import Any
from pydantic import BaseModel, ConfigDict

class Event(BaseModel):
    model_config = ConfigDict(extra="allow")
    session_id: str
    seq: int
    type: str
    ts: str | None = None
    received_at: str | None = None

    def payload(self) -> dict[str, Any]:
        return self.model_dump(exclude_none=False)
