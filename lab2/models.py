import hashlib
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ProductRecord(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    id: str = Field(alias="_id")
    product_code: str
    category_id: str
    product_name: str
    brand: str
    nutrition_grade: str
    modified_at: datetime
    ingested_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @field_validator("modified_at", "ingested_at")
    @classmethod
    def ensure_utc(cls, value: datetime) -> datetime:
        return value.astimezone(timezone.utc)

    @classmethod
    def from_raw_product(cls, raw: dict) -> "ProductRecord":
        unique_material = f"{raw.get('code')}_{raw.get('last_modified_t')}"
        document_id = hashlib.sha256(unique_material.encode()).hexdigest()

        modified_epoch_seconds = int(raw.get("last_modified_t", 0))
        modified_at = datetime.fromtimestamp(modified_epoch_seconds, tz=timezone.utc)

        return cls(
            _id=document_id,
            product_code=str(raw.get("code") or "unknown-code"),
            category_id=extract_category_id(raw),
            product_name=clean_text_field(raw.get("product_name")),
            brand=clean_text_field(raw.get("brands")),
            nutrition_grade=normalize_nutrition_grade(raw.get("nutrition_grades")),
            modified_at=modified_at,
        )


def extract_category_id(raw: dict) -> str:
    categories_tags = raw.get("categories_tags") or []
    if categories_tags:
        return str(categories_tags[-1])
    categories_text = str(raw.get("categories") or "").strip()
    return categories_text.split(",")[0].strip().lower() or "unknown-category"


def clean_text_field(value) -> str:
    text = str(value or "").strip()
    return text.split(",")[0].strip()


def normalize_nutrition_grade(value) -> str:
    grade = str(value or "").strip().lower()
    return grade if grade in {"a", "b", "c", "d", "e"} else "unknown"
