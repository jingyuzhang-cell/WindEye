"""数据集源文件存取 — 域目录扫描、手动导入上传、删除与清空.

所有路径操作以 ``domains.get_domain_dir`` 为根，删除/清空前做 resolve
防路径穿越。上传为追加语义（从不清空已有文件）：
后缀白名单（按域）+ PDF/DOCX 魔数校验 + 时间戳前缀改名 + SHA256。
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from fastapi import HTTPException, UploadFile

from ..domains import get_domain_dir, validate_domain

# 与 pipeline_routes / upload 保持一致的限制
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB（数据集原始文件可能较大）
UPLOAD_CONCURRENCY = 3

# 魔数校验：.pdf → %PDF-；.docx → PK\x03\x04；.txt/.md → 可按文本解码
_MAGIC_CHECKS = {
    ".pdf": lambda head: head.startswith(b"%PDF"),
    ".docx": lambda head: head.startswith(b"PK\x03\x04"),
}


class PathOutsideDomainError(ValueError):
    """relPath 解析后落在域目录之外（疑似路径穿越）。"""


def _safe_name(name: str, max_len: int = 120) -> str:
    """清理文件名中不适合 Windows 的字符，保留中英文与常见符号。"""
    name = (name or "").strip()
    name = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    name = re.sub(r"_+", "_", name)
    if not name:
        name = "untitled"
    return name[:max_len].rstrip(" ._") or "untitled"


def _size_display(size: int) -> str:
    size = max(0, int(size))
    if size < 1024:
        return f"{size} B"
    if size < 1024 ** 2:
        return f"{size / 1024:.1f} KB"
    if size < 1024 ** 3:
        return f"{size / 1024 ** 2:.1f} MB"
    return f"{size / 1024 ** 3:.2f} GB"


def _is_text_like(content: bytes) -> bool:
    """txt/md 校验：UTF-8 或 GB 系编码可解码，且不含大量 NUL 字节。"""
    if b"\x00" in content[:4096]:
        return False
    for encoding in ("utf-8", "gb18030"):
        try:
            content.decode(encoding)
            return True
        except UnicodeDecodeError:
            continue
    return False


# ── 扫描 ───────────────────────────────────────────────────────────────

def scan_domain_files(domain: str) -> dict:
    """递归扫描域目录，返回文件列表与统计（排除 *.part 临时文件）。"""
    validate_domain(domain)
    domain_dir = get_domain_dir(domain)

    files: list[dict] = []
    total_size = 0
    for path in sorted(domain_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix == ".part":
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        total_size += stat.st_size
        files.append({
            "name": path.name,
            "relPath": path.relative_to(domain_dir).as_posix(),
            "suffix": path.suffix.lower(),
            "sizeBytes": stat.st_size,
            "sizeDisplay": _size_display(stat.st_size),
            "modifiedAt": datetime.fromtimestamp(
                stat.st_mtime, tz=timezone.utc
            ).isoformat(),
        })

    # 新文件在前
    files.sort(key=lambda f: f["modifiedAt"], reverse=True)

    return {
        "domain": domain,
        "files": files,
        "stats": {
            "fileCount": len(files),
            "totalSize": total_size,
            "totalSizeDisplay": _size_display(total_size),
        },
    }


# ── 上传（追加语义） ──────────────────────────────────────────────────

async def save_uploads(domain: str, files: Iterable[UploadFile]) -> dict:
    """保存手动导入文件到域目录。

    - 追加语义：从不清空已有文件
    - 后缀必须在该域 allowed_suffixes 内
    - PDF/DOCX 做魔数校验，txt/md 做文本解码校验
    - 保存名：{时间戳}_{安全原文件名}，避免覆盖与重名
    - 全部被拒 → HTTP 400（带明细）；部分成功 → 200 且附 rejected 明细
    """
    spec = validate_domain(domain)
    domain_dir = get_domain_dir(domain)
    allowed = set(spec.allowed_suffixes)

    semaphore = asyncio.Semaphore(UPLOAD_CONCURRENCY)
    saved: list[dict] = []
    rejected: list[dict] = []

    async def _process_one(file: UploadFile) -> None:
        async with semaphore:
            filename = file.filename or "untitled"
            suffix = Path(filename).suffix.lower()
            reason = ""

            if suffix not in allowed:
                reason = (
                    f"不支持的类型 {suffix or '(无后缀)'}，"
                    f"该域仅支持 {' '.join(sorted(allowed))}"
                )
            else:
                content = await file.read()
                if len(content) > MAX_FILE_SIZE:
                    reason = f"文件超过 {MAX_FILE_SIZE // (1024 * 1024)}MB 上限"
                elif not content:
                    reason = "文件为空"
                else:
                    check = _MAGIC_CHECKS.get(suffix)
                    if check is not None and not check(content[:8]):
                        reason = "文件内容与扩展名不匹配（魔数校验失败）"
                    elif check is None and not _is_text_like(content):
                        reason = "文本文件解码失败（非 UTF-8/GBK 编码）"
                    else:
                        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
                        saved_path = domain_dir / f"{stamp}_{_safe_name(Path(filename).stem)}{suffix}"
                        await asyncio.to_thread(saved_path.write_bytes, content)
                        saved.append({
                            "name": filename,
                            "savedName": saved_path.name,
                            "relPath": saved_path.relative_to(domain_dir).as_posix(),
                            "sizeBytes": len(content),
                            "sizeDisplay": _size_display(len(content)),
                            "sha256": hashlib.sha256(content).hexdigest(),
                        })
                        return

            rejected.append({"name": filename, "reason": reason})

    await asyncio.gather(*(_process_one(f) for f in files))

    if not saved and rejected:
        raise HTTPException(
            status_code=400,
            detail={
                "message": "所有文件均被拒绝",
                "rejected": rejected,
            },
        )

    return {
        "success": True,
        "domain": domain,
        "saved": saved,
        "rejected": rejected,
        "count": len(saved),
    }


# ── 删除 / 清空 ───────────────────────────────────────────────────────

def _resolve_inside_domain(domain: str, rel_path: str) -> Path:
    """把 relPath 解析到域目录内的绝对路径；穿越时抛 PathOutsideDomainError。"""
    domain_dir = get_domain_dir(domain).resolve()
    target = (domain_dir / rel_path).resolve()
    try:
        target.relative_to(domain_dir)
    except ValueError:
        raise PathOutsideDomainError(
            f"路径越界: {rel_path!r} 不在域目录 {domain_dir} 内"
        ) from None
    return target


def delete_domain_file(domain: str, rel_path: str) -> dict:
    """删除域目录内的单个文件（relPath 相对域目录，支持子目录）。"""
    validate_domain(domain)
    if not rel_path or rel_path.strip() in ("", ".", "/"):
        raise HTTPException(status_code=400, detail="缺少 relPath 参数")

    try:
        target = _resolve_inside_domain(domain, rel_path.strip().strip("/"))
    except PathOutsideDomainError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not target.exists():
        raise HTTPException(status_code=404, detail=f"文件不存在: {rel_path}")

    if target.is_dir():
        raise HTTPException(
            status_code=400,
            detail="relPath 指向目录，请使用文件路径（清空目录请调用 clear 接口）",
        )

    target.unlink()
    return {"success": True, "domain": domain, "deleted": rel_path}


def clear_domain(domain: str) -> dict:
    """清空域目录下所有文件与子目录（保留域目录本身）。"""
    validate_domain(domain)
    domain_dir = get_domain_dir(domain)

    removed_files = 0
    removed_bytes = 0
    for path in domain_dir.iterdir():
        try:
            if path.is_dir():
                for f in path.rglob("*"):
                    if f.is_file():
                        removed_files += 1
                        try:
                            removed_bytes += f.stat().st_size
                        except OSError:
                            pass
                shutil.rmtree(path, ignore_errors=True)
            elif path.is_file():
                removed_files += 1
                try:
                    removed_bytes += path.stat().st_size
                except OSError:
                    pass
                path.unlink()
        except OSError:
            pass

    return {
        "success": True,
        "domain": domain,
        "removedFiles": removed_files,
        "removedBytes": removed_bytes,
        "removedBytesDisplay": _size_display(removed_bytes),
    }
