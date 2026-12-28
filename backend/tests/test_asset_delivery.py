"""静态资源缓存与 Nginx 传输压缩配置回归测试。"""

import json
import re
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

import main as main_module
from src.config import AppConfig, AuthConfig, StorageConfig

IMMUTABLE_CACHE_CONTROL = "public, max-age=31536000, immutable"
REVALIDATE_CACHE_CONTROL = "no-cache, must-revalidate"
ASSET_MANIFEST_FILENAME = "asset-manifest.json"
NGINX_EXAMPLE = Path(__file__).resolve().parents[2] / "deploy" / "nginx" / "crf-editor.conf.example"
VITE_CONFIG = Path(__file__).resolve().parents[2] / "frontend" / "vite.config.js"
FRONTEND_DIST_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"
FRONTEND_DIST_ASSETS = FRONTEND_DIST_DIR / "assets"
FRONTEND_DIST_MANIFEST = FRONTEND_DIST_DIR / ASSET_MANIFEST_FILENAME

SAMPLE_MANIFEST = {
    "index.html": {
        "file": "assets/index-Ab_3-xY9.js",
        "name": "index",
        "src": "index.html",
        "isEntry": True,
        "imports": ["_vendor-vue-Cd_4-yZ1.js"],
        "css": ["assets/index-Qw_5-erT.css"],
        "assets": ["assets/logo-_aZ9-0bQ.svg"],
    },
    "_vendor-vue-Cd_4-yZ1.js": {
        "file": "assets/vendor-vue-Cd_4-yZ1.js",
        "name": "vendor-vue",
    },
    "src/components/Icon.svg": {
        "file": "assets/icon-Er_6-tyU.svg",
        "src": "src/components/Icon.svg",
    },
}


def _make_config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        auth=AuthConfig(secret_key="asset-delivery-test-key"),
        storage=StorageConfig(upload_path=str(tmp_path / "uploads")),
    )


def _write_manifest(static_dir: Path, manifest: object) -> None:
    (static_dir / ASSET_MANIFEST_FILENAME).write_text(json.dumps(manifest), encoding="utf-8")


@contextmanager
def _asset_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()
    monkeypatch.delenv("CRF_ENV", raising=False)
    monkeypatch.setattr(main_module, "_assets_dir", assets_dir)
    monkeypatch.setattr(main_module, "get_config", lambda: _make_config(tmp_path))
    monkeypatch.setattr(main_module, "init_db", lambda: None)

    with TestClient(main_module.app, raise_server_exceptions=False) as client:
        yield client, assets_dir


@pytest.mark.parametrize(
    "relative_path",
    [
        "assets/index-Ab_3-xY9.js",
        "assets/index-Qw_5-erT.css",
        "assets/logo-_aZ9-0bQ.svg",
        "assets/vendor-vue-Cd_4-yZ1.js",
        "assets/icon-Er_6-tyU.svg",
    ],
)
def test_serve_asset_caches_manifest_declared_assets_immutably(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, relative_path: str
) -> None:
    with _asset_client(tmp_path, monkeypatch) as (client, assets_dir):
        _write_manifest(assets_dir.parent, SAMPLE_MANIFEST)
        filename = Path(relative_path).name
        (assets_dir / filename).write_text("asset-body", encoding="utf-8")
        response = client.get(f"/{relative_path}")

    assert response.status_code == 200
    assert response.text == "asset-body"
    assert response.headers["cache-control"] == IMMUTABLE_CACHE_CONTROL
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


@pytest.mark.parametrize(
    "filename",
    [
        "app.js",
        "app-Ab_3-xY9.js",
        "vendor-12345678.css",
        "app-1234567.js",
        "app-12345678a.js",
        "app-12345678-extra.js",
        "app.12345678.js",
        "app-settings.js",
        "app-abcdefgh.js",
        "app-Ab_3-xY9",
        "vendor-12345678",
    ],
)
def test_serve_asset_revalidates_names_not_declared_by_manifest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filename: str
) -> None:
    with _asset_client(tmp_path, monkeypatch) as (client, assets_dir):
        _write_manifest(assets_dir.parent, SAMPLE_MANIFEST)
        (assets_dir / filename).write_text("asset-body", encoding="utf-8")
        response = client.get(f"/assets/{filename}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == REVALIDATE_CACHE_CONTROL


def test_serve_asset_revalidates_hashed_looking_name_when_manifest_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _asset_client(tmp_path, monkeypatch) as (client, assets_dir):
        (assets_dir / "app-Ab_3-xY9.js").write_text("asset-body", encoding="utf-8")
        response = client.get("/assets/app-Ab_3-xY9.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == REVALIDATE_CACHE_CONTROL


@pytest.mark.parametrize(
    "raw_manifest",
    [
        "",
        "{not json",
        "[]",
        '"string"',
        '{"index.html": "not-an-object"}',
        '{"index.html": {"file": 123, "css": "not-a-list", "assets": [1, "assets/index-Ab_3-xY9.js"]}}',
    ],
)
def test_serve_asset_revalidates_when_manifest_is_corrupt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw_manifest: str
) -> None:
    with _asset_client(tmp_path, monkeypatch) as (client, assets_dir):
        (assets_dir.parent / ASSET_MANIFEST_FILENAME).write_text(raw_manifest, encoding="utf-8")
        (assets_dir / "index-Ab_3-xY9.js").write_text("asset-body", encoding="utf-8")
        response = client.get("/assets/index-Ab_3-xY9.js")

    assert response.status_code == 200
    assert response.headers["cache-control"] == REVALIDATE_CACHE_CONTROL


@pytest.mark.parametrize(
    "invalid_entry",
    [
        "not-an-object",
        {"file": 123},
        {"name": "missing-file"},
        {"file": "assets/broken-Ab_3-xY9.js", "css": "not-a-list"},
        {"file": "assets/broken-Ab_3-xY9.js", "css": ["assets/ok.css", 1]},
        {"file": "assets/broken-Ab_3-xY9.js", "assets": "not-a-list"},
        {"file": "assets/broken-Ab_3-xY9.js", "assets": ["assets/ok.svg", None]},
    ],
)
def test_serve_asset_revalidates_all_when_any_manifest_entry_is_invalid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, invalid_entry: object
) -> None:
    manifest = {
        "index.html": {
            "file": "assets/index-Ab_3-xY9.js",
            "css": ["assets/index-Qw_5-erT.css"],
            "assets": ["assets/logo-_aZ9-0bQ.svg"],
        },
        "broken.html": invalid_entry,
    }

    with _asset_client(tmp_path, monkeypatch) as (client, assets_dir):
        _write_manifest(assets_dir.parent, manifest)
        filenames = ("index-Ab_3-xY9.js", "index-Qw_5-erT.css", "logo-_aZ9-0bQ.svg")
        for filename in filenames:
            (assets_dir / filename).write_text("asset-body", encoding="utf-8")
        responses = [client.get(f"/assets/{filename}") for filename in filenames]

    for response in responses:
        assert response.status_code == 200
        assert response.headers["cache-control"] == REVALIDATE_CACHE_CONTROL


def test_serve_asset_revalidates_stale_asset_after_manifest_rebuild(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _asset_client(tmp_path, monkeypatch) as (client, assets_dir):
        _write_manifest(
            assets_dir.parent,
            {"index.html": {"file": "assets/index-Old1_abc.js"}},
        )
        old_asset = assets_dir / "index-Old1_abc.js"
        old_asset.write_text("old-body", encoding="utf-8")
        old_response = client.get("/assets/index-Old1_abc.js")

        _write_manifest(
            assets_dir.parent,
            {"index.html": {"file": "assets/index-New2_def.js"}},
        )
        new_asset = assets_dir / "index-New2_def.js"
        new_asset.write_text("new-body", encoding="utf-8")
        stale_response = client.get("/assets/index-Old1_abc.js")
        new_response = client.get("/assets/index-New2_def.js")

    assert old_response.status_code == 200
    assert old_response.headers["cache-control"] == IMMUTABLE_CACHE_CONTROL
    assert stale_response.status_code == 200
    assert stale_response.headers["cache-control"] == REVALIDATE_CACHE_CONTROL
    assert new_response.status_code == 200
    assert new_response.headers["cache-control"] == IMMUTABLE_CACHE_CONTROL


def test_serve_asset_missing_manifest_declared_asset_is_not_cached_long_term(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with _asset_client(tmp_path, monkeypatch) as (client, assets_dir):
        _write_manifest(
            assets_dir.parent,
            {"index.html": {"file": "assets/missing-Ab_3-xY9.js"}},
        )
        response = client.get("/assets/missing-Ab_3-xY9.js")

    assert response.status_code == 404
    assert "immutable" not in response.headers.get("cache-control", "")


def test_serve_asset_rejected_path_is_not_cached_long_term(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret_file = tmp_path / "secret-Ab_3-xY9.js"
    secret_file.write_text("TOP-SECRET", encoding="utf-8")

    with _asset_client(tmp_path, monkeypatch) as (client, assets_dir):
        _write_manifest(
            assets_dir.parent,
            {"index.html": {"file": "../secret-Ab_3-xY9.js"}},
        )
        response = client.get("/assets/%2e%2e/secret-Ab_3-xY9.js")

    assert response.status_code == 400
    assert b"TOP-SECRET" not in response.content
    assert "immutable" not in response.headers.get("cache-control", "")


def test_serve_asset_does_not_publicly_serve_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _asset_client(tmp_path, monkeypatch) as (client, assets_dir):
        _write_manifest(assets_dir.parent, SAMPLE_MANIFEST)
        root_response = client.get(f"/{ASSET_MANIFEST_FILENAME}")
        asset_response = client.get(f"/assets/%2e%2e/{ASSET_MANIFEST_FILENAME}")

    assert root_response.status_code == 404
    assert "index-Ab_3-xY9.js" not in root_response.text
    assert asset_response.status_code == 400


@pytest.mark.skipif(
    not FRONTEND_DIST_MANIFEST.is_file(), reason="frontend build manifest not present; run npm run build"
)
def test_current_frontend_dist_assets_are_declared_in_manifest(monkeypatch: pytest.MonkeyPatch) -> None:
    manifest_paths = main_module._load_manifest_asset_paths(FRONTEND_DIST_MANIFEST)
    assets = sorted(path for path in FRONTEND_DIST_ASSETS.iterdir() if path.is_file())

    assert assets
    monkeypatch.setattr(main_module, "_assets_dir", FRONTEND_DIST_ASSETS)
    for asset in assets:
        relative_path = asset.relative_to(FRONTEND_DIST_DIR).as_posix()
        assert relative_path in manifest_paths, relative_path
        assert main_module._asset_cache_control(asset) == IMMUTABLE_CACHE_CONTROL, asset.name


def test_vite_build_emits_visible_manifest_filename_matching_backend() -> None:
    source = VITE_CONFIG.read_text(encoding="utf-8")
    matches = re.findall(r"\bmanifest:\s*['\"]([^'\"]+)['\"]", source)

    assert matches == [ASSET_MANIFEST_FILENAME]
    assert main_module._ASSET_MANIFEST_FILENAME == ASSET_MANIFEST_FILENAME
    assert not main_module._ASSET_MANIFEST_FILENAME.startswith(".")
    assert "/" not in main_module._ASSET_MANIFEST_FILENAME


def _nginx_server_blocks(source: str) -> list[str]:
    blocks: list[str] = []
    depth = 0
    current: list[str] = []
    commented_example = False
    for raw in source.splitlines():
        line = raw.strip()
        if depth == 0:
            commented_example = line.startswith("#")
        if commented_example:
            line = line.removeprefix("#")
        line = line.partition("#")[0].strip()
        if not line:
            continue
        if depth == 0:
            if line.startswith("server {"):
                depth = 1
                current = [line]
            continue
        current.append(line)
        depth += line.count("{") - line.count("}")
        if depth == 0:
            blocks.append("\n".join(current))
    return blocks


def test_nginx_server_block_parser_ignores_comments_and_braces_in_comments() -> None:
    source = "\n".join(
        [
            "server {",
            "    listen 80;  # inline comment with }",
            "    # gzip on;",
            "# gzip on;",
            "    location / {",
            "        proxy_pass http://127.0.0.1:8888;  # }",
            "        # }",
            "    }",
            "}",
            "# server {",
            "#     listen 80;",
            "#     # gzip on;",
            "#     # }",
            "#     location / {",
            "#         proxy_pass http://127.0.0.1:8888;",
            "#     }",
            "# }",
        ]
    )

    blocks = _nginx_server_blocks(source)

    assert len(blocks) == 2
    for block in blocks:
        assert "#" not in block
        assert "gzip on;" not in block
        assert _nginx_server_directives(block) == ["listen 80;"]
        assert _nginx_location_blocks(block) == ["location / {\nproxy_pass http://127.0.0.1:8888;\n}"]


def test_nginx_example_gzips_only_text_assets_for_proxied_responses() -> None:
    source = NGINX_EXAMPLE.read_text(encoding="utf-8")
    allowed_types = {"application/javascript", "text/javascript", "text/css", "image/svg+xml", "application/json"}
    proxy_blocks = [block for block in _nginx_server_blocks(source) if "proxy_pass " in block]

    assert len(proxy_blocks) == 3
    for block in proxy_blocks:
        assert "gzip on;" in block
        assert "gzip_proxied any;" in block
        assert "gzip_vary on;" in block
        assert "gzip_min_length " in block
        gzip_types_lines = [line for line in block.splitlines() if line.startswith("gzip_types ")]
        assert len(gzip_types_lines) == 1
        types = set(gzip_types_lines[0].removeprefix("gzip_types ").removesuffix(";").split())
        assert types == allowed_types
        assert not types & {
            "application/zip",
            "application/msword",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/octet-stream",
        }


ALLOWED_GZIP_TYPES = {"application/javascript", "text/javascript", "text/css", "image/svg+xml", "application/json"}
FORBIDDEN_GZIP_TYPES = {
    "application/zip",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/octet-stream",
}


def _nginx_location_blocks(server_block: str) -> list[str]:
    blocks: list[str] = []
    depth = 0
    current: list[str] = []
    for line in server_block.splitlines()[1:]:
        if depth == 0:
            if line.startswith("location "):
                depth = 1
                current = [line]
            continue
        current.append(line)
        depth += line.count("{") - line.count("}")
        if depth == 0:
            blocks.append("\n".join(current))
    return blocks


def _nginx_server_directives(server_block: str) -> list[str]:
    directives: list[str] = []
    depth = 0
    for line in server_block.splitlines():
        if depth == 1 and line != "}" and not line.endswith("{"):
            directives.append(line)
        depth += line.count("{") - line.count("}")
    return directives


def _gzip_types(location_block: str) -> set[str]:
    lines = [line for line in location_block.splitlines() if line.startswith("gzip_types ")]
    assert len(lines) == 1
    return set(lines[0].removeprefix("gzip_types ").removesuffix(";").split())


def _proxy_pass_target(location_block: str) -> str:
    lines = [line for line in location_block.splitlines() if line.startswith("proxy_pass ")]
    assert len(lines) == 1
    return lines[0].removeprefix("proxy_pass ").removesuffix(";")


def test_nginx_example_enables_gzip_only_in_static_asset_locations() -> None:
    source = NGINX_EXAMPLE.read_text(encoding="utf-8")
    server_blocks = [block for block in _nginx_server_blocks(source) if "proxy_pass " in block]

    assert len(server_blocks) == 3
    asset_headers: list[str] = []
    for server_block in server_blocks:
        directives = _nginx_server_directives(server_block)
        assert "gzip off;" in directives
        assert "gzip on;" not in directives
        assert not any(line.startswith("gzip_types ") for line in directives)

        locations = _nginx_location_blocks(server_block)
        by_header = {block.splitlines()[0]: block for block in locations}
        dynamic_headers = {"location / {", "location /crf/ {"}
        asset_location_headers = {"location /assets/ {", "location /crf/assets/ {"}
        assert len(set(by_header) & dynamic_headers) == 1
        assert len(set(by_header) & asset_location_headers) == 1

        for header in dynamic_headers & set(by_header):
            dynamic = by_header[header]
            assert "gzip off;" in dynamic
            assert "gzip on;" not in dynamic
            assert not any(line.startswith("gzip_types ") for line in dynamic.splitlines())

        for header in asset_location_headers & set(by_header):
            asset = by_header[header]
            asset_headers.append(header)
            assert "gzip on;" in asset
            assert "gzip_proxied any;" in asset
            assert "gzip_vary on;" in asset
            assert "gzip_min_length " in asset
            types = _gzip_types(asset)
            assert types == ALLOWED_GZIP_TYPES
            assert not types & FORBIDDEN_GZIP_TYPES

        for header, block in by_header.items():
            if header not in asset_location_headers:
                assert "gzip on;" not in block

    assert sorted(asset_headers) == ["location /assets/ {", "location /assets/ {", "location /crf/assets/ {"]


def test_nginx_example_asset_locations_keep_proxy_headers_paths_and_timeouts() -> None:
    source = NGINX_EXAMPLE.read_text(encoding="utf-8")
    server_blocks = [block for block in _nginx_server_blocks(source) if "proxy_pass " in block]
    expected_proxy_lines = [
        "proxy_http_version 1.1;",
        "proxy_set_header Host $host;",
        "proxy_set_header X-Real-IP $remote_addr;",
        "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;",
        "proxy_set_header X-Forwarded-Proto $scheme;",
        "proxy_read_timeout 600s;",
        "proxy_send_timeout 600s;",
    ]

    assert len(server_blocks) == 3
    for server_block in server_blocks:
        locations = {block.splitlines()[0]: block for block in _nginx_location_blocks(server_block)}
        if "location /crf/assets/ {" in locations:
            dynamic = locations["location /crf/ {"]
            asset = locations["location /crf/assets/ {"]
            dynamic_target = _proxy_pass_target(dynamic)
            asset_target = _proxy_pass_target(asset)
            assert dynamic_target.endswith("/")
            assert asset_target == f"{dynamic_target}assets/"
        else:
            dynamic = locations["location / {"]
            asset = locations["location /assets/ {"]
            dynamic_target = _proxy_pass_target(dynamic)
            asset_target = _proxy_pass_target(asset)
            assert asset_target == dynamic_target
            parsed_target = urlsplit(dynamic_target)
            assert parsed_target.scheme in {"http", "https"}
            assert parsed_target.netloc
            assert parsed_target.path == ""
            assert parsed_target.query == ""
            assert parsed_target.fragment == ""
            assert not dynamic_target.endswith("/")
        assert "gzip off;" in dynamic
        for line in expected_proxy_lines:
            assert line in dynamic
            assert line in asset
