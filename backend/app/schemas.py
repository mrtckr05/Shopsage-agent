"""Pydantic models shared by the HTTP API and, later, the assistant's tools."""

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class IssueTag(str, Enum):
    battery_life = "battery_life"
    charging = "charging"
    connectivity = "connectivity"
    durability = "durability"
    defective_on_arrival = "defective_on_arrival"
    sound_quality = "sound_quality"
    microphone = "microphone"
    comfort_fit = "comfort_fit"
    overheating = "overheating"
    noise = "noise"
    compatibility = "compatibility"
    display = "display"
    software = "software"
    build_quality = "build_quality"
    misleading = "misleading"
    missing_or_used = "missing_or_used"
    customer_service = "customer_service"
    slow_performance = "slow_performance"


SortOrder = Literal["relevance", "popular", "rating", "price_asc", "price_desc"]


class ProductQuery(BaseModel):
    """Filters for searching the catalog."""

    q: str | None = Field(None, description="Keywords to search in title, brand, features and description.")
    category: str | None = Field(None, description="Top-level category name, exactly as listed by /categories.")
    subcategory: str | None = Field(None, description="Subcategory name within the category.")
    brand: str | None = Field(None, description="Exact brand name.")
    min_price: float | None = Field(None, ge=0, description="Minimum price in USD.")
    max_price: float | None = Field(None, ge=0, description="Maximum price in USD.")
    min_rating: float | None = Field(None, ge=0, le=5, description="Minimum average rating (0-5).")
    exclude_issues: list[IssueTag] = Field(
        default_factory=list,
        description="Drop products whose critical reviews often report any of these problems.",
    )
    issue_threshold: float = Field(
        0.05, ge=0, le=1,
        description="A product counts as having an issue when at least this share of its reviews report it.",
    )
    sort: SortOrder = Field("relevance", description="relevance falls back to popular when q is empty.")
    page: int = Field(1, ge=1)
    page_size: int = Field(24, ge=1, le=60)


class ProductSummary(BaseModel):
    id: str
    title: str
    brand: str | None
    price: float
    average_rating: float | None
    rating_count: int | None
    category: str
    subcategory: str | None
    image_url: str
    thumb_url: str | None


class ProductIssue(BaseModel):
    tag: str
    label: str
    mentions: int
    reviews_seen: int
    share: float


class ProductImage(BaseModel):
    thumb: str | None = None
    large: str | None = None
    hi_res: str | None = None


class ProductDetail(ProductSummary):
    category_path: str
    description: str | None
    features: list[str]
    details: dict[str, Any]
    images: list[ProductImage]
    issues: list[ProductIssue]


class ProductPage(BaseModel):
    items: list[ProductSummary]
    total: int
    page: int
    page_size: int


class Review(BaseModel):
    id: int
    rating: float
    title: str | None
    text: str
    helpful_votes: int
    verified_purchase: bool
    created_at: str | None


class Issue(BaseModel):
    tag: str
    label: str
    description: str


class Subcategory(BaseModel):
    name: str
    count: int


class Category(BaseModel):
    name: str
    count: int
    subcategories: list[Subcategory]


class CartItem(BaseModel):
    product: ProductSummary
    quantity: int
    line_total: float


class Cart(BaseModel):
    items: list[CartItem]
    item_count: int
    total: float


class CartAdd(BaseModel):
    product_id: str
    quantity: int = Field(1, ge=1, le=99)


class CartUpdate(BaseModel):
    quantity: int = Field(ge=0, le=99, description="0 removes the item.")


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    history: list[ChatMessage] = Field(default_factory=list, max_length=40)
