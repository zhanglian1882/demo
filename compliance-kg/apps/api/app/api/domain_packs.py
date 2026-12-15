"""领域包接口：查看已加载契约、版本锁状态与校验结果。"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from compliance_core.config import Settings, get_settings
from app.errors import ApiError
from app.schemas import DomainPackOut
from compliance_core.domain_pack import (
    DomainPack,
    DomainPackError,
    discover_packs,
    load_domain_pack,
)

router = APIRouter(prefix="/v1/domain-packs", tags=["domain-packs"])


def _load_all(settings: Settings) -> list[DomainPack]:
    try:
        return discover_packs(settings.domain_pack_root, verify_lock=True)
    except DomainPackError as exc:
        raise ApiError(
            500, "DOMAIN_PACK_INVALID", f"领域包加载失败: {type(exc).__name__}: {exc}"
        ) from exc


def _to_out(pack: DomainPack) -> DomainPackOut:
    summary = pack.summary()
    return DomainPackOut.model_validate(summary)


@router.get("", response_model=list[DomainPackOut], summary="已加载的领域包列表")
def list_domain_packs(settings: Settings = Depends(get_settings)) -> list[DomainPackOut]:
    return [_to_out(p) for p in _load_all(settings)]


@router.get("/{pack_id}", response_model=DomainPackOut, summary="领域包详情")
def get_domain_pack(
    pack_id: str, settings: Settings = Depends(get_settings)
) -> DomainPackOut:
    for pack in _load_all(settings):
        if pack.pack_id == pack_id:
            return _to_out(pack)
    raise ApiError(404, "DOMAIN_PACK_NOT_FOUND", f"领域包不存在: {pack_id}")


@router.post(
    "/{pack_id}/validate",
    summary="重新校验领域包（Schema + 引用文件 + 版本锁）",
)
def validate_domain_pack(
    pack_id: str, settings: Settings = Depends(get_settings)
) -> dict:
    pack_dir = settings.domain_pack_root / pack_id
    try:
        pack = load_domain_pack(pack_dir, verify_lock=True)
    except DomainPackError as exc:
        raise ApiError(
            422, "DOMAIN_PACK_INVALID", f"{type(exc).__name__}: {exc}"
        ) from exc
    return {
        "valid": True,
        "packId": pack.pack_id,
        "version": pack.version,
        "digest": pack.digest,
        "locked": pack.locked,
        "fileCount": len(pack.files),
    }
