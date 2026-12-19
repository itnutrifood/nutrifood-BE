from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MediaType = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        min_length=3,
        max_length=100,
        pattern=r"^[a-z0-9.+-]+/[a-z0-9.+-]+$",
    ),
]


class AssetPurpose(StrEnum):
    PRODUCT_IMAGE = "product_image"
    SUBSCRIPTION_PLAN_IMAGE = "subscription_plan_image"
    USER_AVATAR = "user_avatar"


class AdminAssetPurpose(StrEnum):
    """Purposes uploadable through the admin asset API; owner-scoped purposes are excluded."""

    PRODUCT_IMAGE = AssetPurpose.PRODUCT_IMAGE.value
    SUBSCRIPTION_PLAN_IMAGE = AssetPurpose.SUBSCRIPTION_PLAN_IMAGE.value


class AssetUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: AdminAssetPurpose
    content_type: MediaType
    size_bytes: int = Field(ge=1)


class AssetUploadDescriptor(BaseModel):
    """Upload descriptor for endpoints whose asset purpose is implied by the route."""

    model_config = ConfigDict(extra="forbid")

    content_type: MediaType
    size_bytes: int = Field(ge=1)


class AssetUploadCreated(BaseModel):
    upload_id: UUID
    purpose: AssetPurpose
    upload_url: str
    method: Literal["PUT"] = "PUT"
    headers: dict[str, str]
    expires_at: datetime


class AssetUploadCompletion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: AdminAssetPurpose
    content_type: MediaType
    size_bytes: int = Field(ge=1)


class ImageAssetMetadata(BaseModel):
    type: Literal["image"] = "image"
    width: int = Field(ge=1)
    height: int = Field(ge=1)


class AssetRead(BaseModel):
    id: UUID
    purpose: AssetPurpose
    object_key: str
    url: str
    content_type: MediaType
    size_bytes: int = Field(ge=1)
    metadata: ImageAssetMetadata
