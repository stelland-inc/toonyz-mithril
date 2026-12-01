"""The copy the campaign mutates, and the proofs that nothing else changes (X-E safety requirements 1 and 2).

- ``extract_archive`` writes ``git archive <commit> -- <paths>`` into an empty directory outside the worktree, and keeps
  the SHA-256 of every member as the archive gave it.
- ``blob_check`` re-reads the commit's tree (``git ls-tree``) and checks that every copied file has the commit's blob id,
  so the copy is the commit (files that a ``.gitattributes`` filter changes on export are listed, not hidden).
- ``manifest`` hashes a directory, so the copy is checked before and after the campaign.
- ``worktree_state`` hashes a worktree (HEAD, ``git status``, every tracked and untracked file, and every file under the
  paths given, ignored ones included), so the campaign can show it left the worktree unchanged.

Nothing here writes into a repository or a worktree.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
from pathlib import Path, PurePosixPath


class CopyError(RuntimeError):
    pass


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def digest(mapping: dict) -> str:
    """SHA-256 of a mapping in a canonical JSON form."""
    return sha256_bytes(json.dumps(mapping, sort_keys=True, separators=(",", ":")).encode("utf-8"))


def git(repo: Path | str, *args: str) -> bytes:
    # --no-optional-locks: `git status` must never take index.lock or refresh the index of a checkout that other
    # sessions are using; this module only reads.
    proc = subprocess.run(["git", "--no-optional-locks", "-C", str(repo), *args], capture_output=True, check=False)
    if proc.returncode != 0:
        raise CopyError(f"git {' '.join(args)} failed: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout


def resolve_commit(repo: Path | str, rev: str) -> str:
    return git(repo, "rev-parse", "--verify", f"{rev}^{{commit}}").decode().strip()


def show_file(repo: Path | str, commit: str, path: str) -> bytes | None:
    """The file at ``path`` (from the repository root) in ``commit``, or None when it does not exist there."""
    proc = subprocess.run(["git", "--no-optional-locks", "-C", str(repo), "show", f"{commit}:{path}"],
                          capture_output=True, check=False)
    return proc.stdout if proc.returncode == 0 else None


def _safe_member(name: str) -> PurePosixPath:
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts:
        raise CopyError(f"unsafe path in the archive: {name!r}")
    return p


def extract_archive(repo: Path | str, commit: str, paths: list[str], dest: Path,
                    exclude: frozenset[str] = frozenset()) -> dict[str, str]:
    """Extract the archive into the empty directory ``dest``. Returns {relative path: sha256} as the archive gave it
    (a symlink is hashed as ``symlink:<target>``). Members in ``exclude`` are not written: paths that this file system
    cannot store apart (the caller names them, and the evidence records them)."""
    dest = Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise CopyError(f"the copy directory is not empty: {dest}")
    dest.mkdir(parents=True, exist_ok=True)
    data = git(repo, "archive", "--format=tar", commit, "--", *paths)
    members: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
        for m in tar.getmembers():
            if m.name == "pax_global_header" or m.type in (tarfile.XGLTYPE, tarfile.XHDTYPE):
                continue
            rel = _safe_member(m.name)
            if str(rel) in exclude:
                continue
            target = dest / rel
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif m.issym():
                resolved = os.path.normpath(os.path.join(str(rel.parent), m.linkname))
                if os.path.isabs(m.linkname) or resolved == ".." or resolved.startswith("../"):
                    raise CopyError(f"symlink leaves the copy: {m.name} -> {m.linkname}")
                target.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(m.linkname, target)
                members[str(rel)] = "symlink:" + m.linkname
            elif m.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                body = tar.extractfile(m).read()
                target.write_bytes(body)
                os.chmod(target, 0o755 if m.mode & 0o100 else 0o644)
                members[str(rel)] = sha256_bytes(body)
            else:
                raise CopyError(f"unexpected archive member type for {m.name}")
    return members


def manifest(root: Path, exclude_dirs: tuple[str, ...] = ()) -> dict[str, str]:
    """{relative path: sha256} of every file and symlink under ``root``."""
    root = Path(root)
    out: dict[str, str] = {}
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        rel_dir = Path(dirpath).relative_to(root)
        keep = []
        for d in sorted(dirnames):
            full = Path(dirpath) / d
            rel = str(rel_dir / d) if str(rel_dir) != "." else d
            if full.is_symlink():
                out[rel] = "symlink:" + os.readlink(full)
            elif d not in exclude_dirs:
                keep.append(d)
        dirnames[:] = keep
        for f in sorted(filenames):
            full = Path(dirpath) / f
            rel = str(rel_dir / f) if str(rel_dir) != "." else f
            out[rel] = "symlink:" + os.readlink(full) if full.is_symlink() else sha256_file(full)
    return out


def manifest_diff(before: dict[str, str], after: dict[str, str]) -> dict[str, list[str]]:
    return {
        "added": sorted(set(after) - set(before)),
        "removed": sorted(set(before) - set(after)),
        "changed": sorted(k for k in set(before) & set(after) if before[k] != after[k]),
    }


def _blob_id(data: bytes, object_format: str) -> str:
    header = f"blob {len(data)}\0".encode()
    return (hashlib.sha256 if object_format == "sha256" else hashlib.sha1)(header + data).hexdigest()


def blob_check(repo: Path | str, commit: str, paths: list[str], dest: Path,
               exclude: frozenset[str] = frozenset()) -> dict:
    """Check every file of the copy (except ``exclude``) against the commit's blob ids."""
    object_format = git(repo, "rev-parse", "--show-object-format").decode().strip() or "sha1"
    listing = git(repo, "ls-tree", "-r", "-z", "--full-tree", commit, "--", *paths).decode("utf-8", "surrogateescape")
    checked, matching, mismatched, missing = 0, 0, [], []
    for entry in filter(None, listing.split("\0")):
        meta, path = entry.split("\t", 1)
        mode, kind, blob = meta.split()
        if kind != "blob" or path in exclude:
            continue
        checked += 1
        local = Path(dest) / path
        if mode == "120000":
            data = os.readlink(local).encode() if local.is_symlink() else None
        else:
            data = local.read_bytes() if local.is_file() and not local.is_symlink() else None
        if data is None:
            missing.append(path)
        elif _blob_id(data, object_format) == blob:
            matching += 1
        else:
            mismatched.append(path)
    return {"object_format": object_format, "checked": checked, "matching": matching, "mismatched": mismatched,
            "missing": missing}


def make_copy(repo: Path | str, commit: str, paths: list[str], dest: Path,
              overlay_root: Path | None = None, overlays: tuple[str, ...] = (),
              exclude: tuple[str, ...] = ()) -> dict:
    """The verified copy: the archive, then any overlay files (each from ``overlay_root``, SHA-256 checked). Returns
    the copy's record. Raises ``CopyError`` when the copy is not exactly the commit (plus the overlays)."""
    excluded = frozenset(exclude)
    members = extract_archive(repo, commit, paths, dest, excluded)
    extracted = manifest(dest)
    if extracted != members:
        raise CopyError(f"the extracted copy differs from the archive: {manifest_diff(members, extracted)}")
    blobs = blob_check(repo, commit, paths, dest, excluded)
    if blobs["missing"] or blobs["mismatched"] or blobs["checked"] != len(members):
        # A mismatch (for example a .gitattributes export filter) means the copy is not the commit: refuse it
        # (review H-2) rather than list it and go on.
        raise CopyError(f"the copy does not hold the commit's files exactly: {blobs}")
    applied = []
    for rel in overlays:
        if overlay_root is None:
            raise CopyError("overlay files need an overlay root")
        _safe_member(rel)
        src = Path(overlay_root) / rel
        if not src.is_file() or src.is_symlink():
            raise CopyError(f"overlay file missing or not a regular file: {src}")
        dst = Path(dest) / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        a, b = sha256_file(src), sha256_file(dst)
        if a != b:
            raise CopyError(f"overlay copy differs: {rel}")
        applied.append({"path": rel, "sha256": a, "in_commit": rel in members})
    after = manifest(dest)
    return {"commit": commit, "paths": list(paths), "dir": str(dest), "files": len(after),
            "archive_sha256": digest(members), "blob_check": blobs, "overlays": applied, "excluded": sorted(excluded),
            "manifest_sha256": digest(after), "_manifest": after}


def quick_snapshot(root: Path, exclude: tuple[str, ...] = ()) -> dict[str, tuple[int, int]]:
    """{relative path: (size, mtime in ns)} of every file and symlink under ``root``, except ``exclude``: a cheap check,
    run after every test run, that the run left the copy as it was (review H-2)."""
    root = Path(root)
    out: dict[str, tuple[int, int]] = {}
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        for f in filenames:
            full = Path(dirpath) / f
            rel = str(full.relative_to(root))
            if rel in exclude:
                continue
            st = full.lstat()
            out[rel] = (st.st_size, st.st_mtime_ns)
        for d in _dirnames:
            full = Path(dirpath) / d
            if full.is_symlink():
                st = full.lstat()
                out[str(full.relative_to(root))] = (st.st_size, st.st_mtime_ns)
    return out


def git_worktrees(repo: Path | str) -> list[Path]:
    """Every worktree of the repository (``git worktree list``), the main checkout included."""
    try:
        out = git(repo, "worktree", "list", "--porcelain").decode("utf-8", "surrogateescape")
    except CopyError:
        return []
    return [Path(line[len("worktree "):]) for line in out.splitlines() if line.startswith("worktree ")]


def worktree_state(path: Path | str, deep_paths: tuple[str, ...] = ()) -> dict:
    """HEAD, status and file hashes of a worktree. ``deep_paths`` (relative) are hashed in full, ignored files too."""
    path = Path(path)
    head = git(path, "rev-parse", "HEAD").decode().strip()
    status = git(path, "status", "--porcelain=v1", "-z", "--untracked-files=all").decode("utf-8", "surrogateescape")
    files = git(path, "ls-files", "-z", "--cached", "--others", "--exclude-standard").decode("utf-8", "surrogateescape")
    hashes: dict[str, str] = {}
    for rel in sorted(set(filter(None, files.split("\0")))):
        full = path / rel
        if full.is_symlink():
            hashes[rel] = "symlink:" + os.readlink(full)
        elif full.is_file():
            hashes[rel] = sha256_file(full)
        else:
            hashes[rel] = "absent"
    deep: dict[str, str] = {}
    for rel in deep_paths:
        if (path / rel).is_dir():
            for k, v in manifest(path / rel).items():
                deep[f"{rel}/{k}"] = v
    return {"path": str(path), "head": head, "status_sha256": sha256_bytes(status.encode("utf-8", "surrogateescape")),
            "status_entries": len([s for s in status.split("\0") if s]), "files": len(hashes),
            "files_sha256": digest(hashes), "deep_paths": list(deep_paths), "deep_files": len(deep),
            "deep_sha256": digest(deep)}


def same_state(before: dict, after: dict) -> bool:
    keys = ("head", "status_sha256", "files_sha256", "deep_sha256")
    return all(before[k] == after[k] for k in keys)
