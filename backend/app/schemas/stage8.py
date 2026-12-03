from pydantic import BaseModel, Field


class DoNotProcessRequest(BaseModel):
    do_not_process: bool
    reason: str | None = Field(default=None, max_length=500, description="Shown to anyone who tries to process the meeting")
    delete_audio: bool = Field(default=False, description="When switching ON: also delete the stored recording now (cannot be undone)")
