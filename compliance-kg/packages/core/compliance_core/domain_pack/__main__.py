"""领域包命令行工具。

用法：
    python -m compliance_core.domain_pack validate domain-packs/audit
    python -m compliance_core.domain_pack lock     domain-packs/audit
    python -m compliance_core.domain_pack show     domain-packs/audit
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from compliance_core.domain_pack.loader import (
    DomainPackError,
    load_domain_pack,
    lock_domain_pack,
)


def _cmd_validate(path: Path) -> int:
    pack = load_domain_pack(path, verify_lock=False)
    print(
        f"[OK] {pack.pack_id}@{pack.version} 校验通过："
        f"{len(pack.files)} 个引用文件，digest={pack.digest}"
    )
    return 0


def _cmd_lock(path: Path) -> int:
    lock = lock_domain_pack(path)
    print(f"[OK] 已写入版本锁 {path / 'manifest.lock.json'}：digest={lock.digest}")
    return 0


def _cmd_show(path: Path) -> int:
    pack = load_domain_pack(path, verify_lock=True)
    print(json.dumps(pack.summary(), ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m compliance_core.domain_pack")
    parser.add_argument("command", choices=["validate", "lock", "show"])
    parser.add_argument("pack_dir", help="领域包目录，例如 domain-packs/audit")
    args = parser.parse_args(argv)
    path = Path(args.pack_dir)
    try:
        if args.command == "validate":
            return _cmd_validate(path)
        if args.command == "lock":
            return _cmd_lock(path)
        return _cmd_show(path)
    except DomainPackError as exc:
        print(f"[FAIL] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
