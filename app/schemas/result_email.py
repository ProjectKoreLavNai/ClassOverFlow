from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

StudentId = Annotated[int, Field(gt=0)]
CategoryName = Annotated[str, Field(min_length=1, max_length=150)]


class ResultEmailRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_ids: list[StudentId] | None = Field(
        default=None, min_length=1, description="Null sends to every enrolled student."
    )
    assessment_names: list[CategoryName] | None = Field(
        default=None, min_length=1, description="Null sends every category and the total."
    )
