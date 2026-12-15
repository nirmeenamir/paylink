
from __future__ import annotations

import uuid

from sqlalchemy import Boolean, ForeignKey, String, Uuid, text
from sqlalchemy.orm import Mapped, mapped_column

from src.biller_catalog.domain.catalog import Biller, BillerService, ServiceField
from src.core.database import Base
from src.shared.money import Money, MoneyType


class BillerModel(Base):
    __tablename__ = "billers"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    protocol: Mapped[str] = mapped_column(String(32))

    def to_domain(self) -> Biller:
        return Biller(
            code=self.code,
            name=self.name,
            protocol=self.protocol,
            is_active=self.is_active,
        )

class BillerServiceModel(Base):
    __tablename__ = "biller_services"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    biller_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("billers.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    min_amount: Mapped[Money] = mapped_column(MoneyType())
    max_amount: Mapped[Money] = mapped_column(MoneyType())
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    has_inquiry: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )

    def to_domain(self) -> BillerService:
        return BillerService(
            name=self.name,
            min_amount=self.min_amount,
            max_amount=self.max_amount,
            is_active=self.is_active,
            has_inquiry=self.has_inquiry,
        )

class ServiceFieldModel(Base):
    __tablename__ = "service_fields"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    service_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("biller_services.id"), index=True
    )
    field_name: Mapped[str] = mapped_column(String(64))
    field_label: Mapped[str] = mapped_column(String(120))
    is_required: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true")
    )
    validation_pattern: Mapped[str | None] = mapped_column(String(200))

    def to_domain(self) -> ServiceField:
        return ServiceField(
            field_name=self.field_name,
            field_label=self.field_label,
            is_required=self.is_required,
            validation_pattern=self.validation_pattern,
        )
