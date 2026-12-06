"""Tenant-scoped Policy & PolicyVersion management service."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.exceptions import ConflictError, NotFoundError
from app.engines.contracts import PolicySnapshot
from app.engines.policy_engine.default_policies import DEFAULT_POLICY_DEFINITIONS
from app.models import Policy, PolicyVersion
from app.schemas.policy import PolicyCreateRequest, PolicyUpdateRequest


class PolicyService:
    """Manages versioned compliance policies with tenant isolation."""

    @staticmethod
    def seed_default_policies(db: Session, tenant_id: UUID) -> list[Policy]:
        existing = list(db.scalars(select(Policy).where(Policy.tenant_id == tenant_id)).all())
        if existing:
            return existing

        created: list[Policy] = []
        for pdef in DEFAULT_POLICY_DEFINITIONS:
            policy = Policy(
                tenant_id=tenant_id,
                code=pdef["code"],
                name=pdef["name"],
                description=pdef["description"],
                category=pdef["category"],
                severity=pdef["severity"],
                detection_method=pdef["detection_method"],
                rule_config=pdef["rule_config"],
                criticality_weight=pdef["criticality_weight"],
                enabled=pdef["enabled"],
                current_version=1,
            )
            db.add(policy)
            db.flush()

            ver = PolicyVersion(
                tenant_id=tenant_id,
                policy_id=policy.id,
                version=1,
                code=policy.code,
                name=policy.name,
                description=policy.description,
                category=policy.category,
                severity=policy.severity,
                detection_method=policy.detection_method,
                rule_config=policy.rule_config,
                criticality_weight=policy.criticality_weight,
                enabled=policy.enabled,
            )
            db.add(ver)
            created.append(policy)

        db.flush()
        return created

    @staticmethod
    def list_policies(db: Session, tenant_id: UUID) -> list[Policy]:
        return list(
            db.scalars(
                select(Policy)
                .options(selectinload(Policy.versions))
                .where(Policy.tenant_id == tenant_id)
                .order_by(Policy.code.asc())
            ).all()
        )

    @staticmethod
    def create_policy(db: Session, tenant_id: UUID, req: PolicyCreateRequest) -> Policy:
        existing = db.scalar(
            select(Policy).where(Policy.tenant_id == tenant_id, Policy.code == req.code)
        )
        if existing is not None:
            raise ConflictError(f"Policy with code '{req.code}' already exists for this tenant.")

        policy = Policy(
            tenant_id=tenant_id,
            code=req.code,
            name=req.name,
            description=req.description,
            category=req.category.value,
            severity=req.severity.value,
            detection_method=req.detection_method.value,
            rule_config=req.rule_config,
            criticality_weight=req.criticality_weight,
            enabled=req.enabled,
            current_version=1,
        )
        db.add(policy)
        db.flush()

        ver = PolicyVersion(
            tenant_id=tenant_id,
            policy_id=policy.id,
            version=1,
            code=policy.code,
            name=policy.name,
            description=policy.description,
            category=policy.category,
            severity=policy.severity,
            detection_method=policy.detection_method,
            rule_config=policy.rule_config,
            criticality_weight=policy.criticality_weight,
            enabled=policy.enabled,
        )
        db.add(ver)
        db.commit()
        db.refresh(policy)
        return db.scalar(
            select(Policy).options(selectinload(Policy.versions)).where(Policy.id == policy.id)
        )  # type: ignore[return-value]

    @staticmethod
    def update_policy(
        db: Session, tenant_id: UUID, policy_id: UUID, req: PolicyUpdateRequest
    ) -> Policy:
        policy = db.scalar(
            select(Policy)
            .options(selectinload(Policy.versions))
            .where(Policy.tenant_id == tenant_id, Policy.id == policy_id)
        )
        if policy is None:
            raise NotFoundError("Policy not found.")

        if req.name is not None:
            policy.name = req.name
        if req.description is not None:
            policy.description = req.description
        if req.category is not None:
            policy.category = req.category.value
        if req.severity is not None:
            policy.severity = req.severity.value
        if req.detection_method is not None:
            policy.detection_method = req.detection_method.value
        if req.rule_config is not None:
            policy.rule_config = req.rule_config
        if req.criticality_weight is not None:
            policy.criticality_weight = req.criticality_weight
        if req.enabled is not None:
            policy.enabled = req.enabled

        policy.current_version += 1
        db.flush()

        ver = PolicyVersion(
            tenant_id=tenant_id,
            policy_id=policy.id,
            version=policy.current_version,
            code=policy.code,
            name=policy.name,
            description=policy.description,
            category=policy.category,
            severity=policy.severity,
            detection_method=policy.detection_method,
            rule_config=policy.rule_config,
            criticality_weight=policy.criticality_weight,
            enabled=policy.enabled,
        )
        db.add(ver)
        db.commit()
        db.expire(policy, ["versions"])
        return db.scalar(
            select(Policy).options(selectinload(Policy.versions)).where(Policy.id == policy.id)
        )  # type: ignore[return-value]

    @staticmethod
    def get_active_snapshots(db: Session, tenant_id: UUID) -> tuple[list[PolicySnapshot], str]:
        policies = list(
            db.scalars(
                select(Policy)
                .where(Policy.tenant_id == tenant_id, Policy.enabled.is_(True))
                .order_by(Policy.code.asc())
            ).all()
        )
        snapshots: list[PolicySnapshot] = []
        bundle_parts: list[str] = []
        for p in policies:
            latest_ver = db.scalar(
                select(PolicyVersion).where(
                    PolicyVersion.policy_id == p.id,
                    PolicyVersion.version == p.current_version,
                )
            )
            if latest_ver is None:
                latest_ver = PolicyVersion(
                    tenant_id=p.tenant_id,
                    policy_id=p.id,
                    version=p.current_version,
                    code=p.code,
                    name=p.name,
                    description=p.description,
                    category=p.category,
                    severity=p.severity,
                    detection_method=p.detection_method,
                    rule_config=p.rule_config,
                    criticality_weight=p.criticality_weight,
                    enabled=p.enabled,
                )
                db.add(latest_ver)
                db.flush()
            ver_id = latest_ver.id
            snapshots.append(
                PolicySnapshot(
                    policy_id=p.id,
                    policy_version_id=ver_id,
                    version=p.current_version,
                    code=p.code,
                    name=p.name,
                    description=p.description,
                    category=p.category,
                    severity=p.severity,
                    detection_method=p.detection_method,
                    rule_config=p.rule_config,
                    criticality_weight=p.criticality_weight,
                    enabled=p.enabled,
                )
            )
            bundle_parts.append(f"{p.code}:v{p.current_version}")

        bundle_str = ",".join(bundle_parts)[:200]
        return snapshots, bundle_str
