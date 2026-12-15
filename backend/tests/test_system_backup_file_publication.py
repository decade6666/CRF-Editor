"""C7-B managed-file publication: exclusive no-overwrite Logo create/copy + clone.

These behavioral tests complement the AST inventory in
``test_system_backup_file_mutations.py``: they prove the actual file is never
clobbered, that a colliding name refuses/retries boundedly, and that a failing
copy removes only the file it created.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.services import logo_storage_service as svc

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def upload_dir(tmp_path):
    return tmp_path


@pytest.fixture(autouse=True)
def _patch_config(upload_dir, monkeypatch):
    monkeypatch.setattr(svc, "get_config", lambda: SimpleNamespace(upload_path=str(upload_dir)))


# ---- prepare_new_file: exclusive create ----


def test_should_refuse_to_overwrite_prior_project_logo_on_collision(upload_dir, monkeypatch):
    upload_dir.joinpath("logos").mkdir(parents=True, exist_ok=True)
    victim = upload_dir / "logos" / "aaaa.png"
    victim.write_bytes(b"existing-project-logo")

    names = iter(["aaaa.png", "bbbb.png"])
    monkeypatch.setattr(svc.uuid, "uuid4", lambda: SimpleNamespace(hex=next(names).rsplit(".", 1)[0]))

    rel = svc.prepare_new_file("logos", PNG, "png")
    assert rel == "bbbb.png"
    assert victim.read_bytes() == b"existing-project-logo"
    assert (upload_dir / "logos" / "bbbb.png").read_bytes() == PNG


def test_should_refuse_to_overwrite_prior_organization_logo_on_collision(upload_dir, monkeypatch):
    upload_dir.joinpath("organization-logos").mkdir(parents=True, exist_ok=True)
    victim = upload_dir / "organization-logos" / "cccc.jpg"
    victim.write_bytes(b"existing-org-logo")

    names = iter(["cccc", "dddd"])
    monkeypatch.setattr(svc.uuid, "uuid4", lambda: SimpleNamespace(hex=next(names)))

    rel = svc.prepare_new_file("organization-logos", PNG, "jpg")
    assert rel == "dddd.jpg"
    assert victim.read_bytes() == b"existing-org-logo"


def test_should_refuse_symlink_target_instead_of_following_it(upload_dir, monkeypatch, tmp_path):
    upload_dir.joinpath("logos").mkdir(parents=True, exist_ok=True)
    outside = tmp_path / "outside-target.png"
    outside.write_bytes(b"must-survive")
    (upload_dir / "logos" / "eeee.png").symlink_to(outside)

    names = iter(["eeee", "ffff"])
    monkeypatch.setattr(svc.uuid, "uuid4", lambda: SimpleNamespace(hex=next(names)))

    rel = svc.prepare_new_file("logos", PNG, "png")
    assert rel == "ffff.png"
    assert outside.read_bytes() == b"must-survive"


def test_should_fail_boundedly_after_repeated_name_collisions(upload_dir, monkeypatch):
    upload_dir.joinpath("logos").mkdir(parents=True, exist_ok=True)
    (upload_dir / "logos" / "gggg.png").write_bytes(b"held")

    monkeypatch.setattr(svc.uuid, "uuid4", lambda: SimpleNamespace(hex="gggg"))
    with pytest.raises(OSError):
        svc.prepare_new_file("logos", PNG, "png")
    assert (upload_dir / "logos" / "gggg.png").read_bytes() == b"held"


# ---- copy_file_for_project: exclusive create ----


def test_should_not_clobber_prior_target_when_copy_name_collides(upload_dir, monkeypatch):
    org = upload_dir / "organization-logos"
    org.mkdir(parents=True, exist_ok=True)
    (org / "src.png").write_bytes(PNG)
    logos = upload_dir / "logos"
    logos.mkdir(parents=True, exist_ok=True)
    victim = logos / "hhhh.png"
    victim.write_bytes(b"do-not-touch")

    names = iter(["hhhh", "iiii"])
    monkeypatch.setattr(svc.uuid, "uuid4", lambda: SimpleNamespace(hex=next(names)))

    rel = svc.copy_file_for_project("organization-logos", "src.png")
    assert rel == "iiii.png"
    assert victim.read_bytes() == b"do-not-touch"
    assert (logos / rel).read_bytes() == PNG


# ---- clone direct-copy helper ----


def test_should_reserve_clone_target_exclusively_without_truncating(tmp_path, monkeypatch):
    from src.services.project_clone_service import ProjectCloneService

    config = SimpleNamespace(upload_path=str(tmp_path))
    monkeypatch.setattr("src.services.project_clone_service.get_config", lambda: config)
    logos = tmp_path / "logos"
    logos.mkdir()
    (logos / "source-logo.png").write_bytes(PNG)
    victim = logos / "jjjj.png"
    victim.write_bytes(b"prior-clone-bytes")

    import uuid as _uuid

    names = iter(["jjjj", "kkkk"])
    monkeypatch.setattr(_uuid, "uuid4", lambda: SimpleNamespace(hex=next(names)))

    session = SimpleNamespace(info={})
    result = ProjectCloneService._copy_logo_file("source-logo.png", session)
    assert result == "kkkk.png"
    assert victim.read_bytes() == b"prior-clone-bytes"
    assert (logos / result).read_bytes() == PNG


def test_should_remove_only_own_reserved_file_when_clone_copy_fails(tmp_path, monkeypatch):
    from src.services.project_clone_service import ProjectCloneService
    import shutil as _shutil

    config = SimpleNamespace(upload_path=str(tmp_path))
    monkeypatch.setattr("src.services.project_clone_service.get_config", lambda: config)
    logos = tmp_path / "logos"
    logos.mkdir()
    (logos / "source-logo.png").write_bytes(PNG)

    def fail_copy(*_args, **_kwargs):
        raise OSError("synthetic copy failure")

    monkeypatch.setattr(_shutil, "copy2", fail_copy)
    session = SimpleNamespace(info={})

    with pytest.raises(OSError):
        ProjectCloneService._copy_logo_file("source-logo.png", session)
    # Only the source remains; the empty reservation was removed.
    assert sorted(p.name for p in logos.iterdir()) == ["source-logo.png"]
    assert session.info == {}
