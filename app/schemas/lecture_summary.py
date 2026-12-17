from pydantic import BaseModel, ConfigDict, Field


class LectureSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    overview: str = Field(min_length=10, max_length=3000)
    key_concepts: list[str] = Field(default_factory=list, max_length=20)
    important_definitions: list[dict[str, str]] = Field(default_factory=list, max_length=30)
    formulas_rules: list[str] = Field(default_factory=list, max_length=20)
    key_examples: list[str] = Field(default_factory=list, max_length=20)
    main_takeaways: list[str] = Field(default_factory=list, max_length=20)
