import importlib.util
import os
from pathlib import Path
from unittest.mock import Mock

import pytest

from download_cleanup.bootstrap import bootstrap
from download_cleanup.domain import Media, scoped_path, validate_download_paths
from download_cleanup.filesystem import Filesystem
from download_cleanup.ledger import Ledger


def test_bootstrap_uses_history_hashes_and_hardlinks_for_existing_media(tmp_path):
    data = tmp_path / "data"
    library = data / "media/tv/Example"
    library.mkdir(parents=True)
    downloads = data / "torrents"
    downloads.mkdir()
    (downloads / "Example.mkv").write_bytes(b"media")
    os.link(downloads / "Example.mkv", library / "Episode.mkv")
    media = Media("sonarr", 12, 1234, "Example", "/data/media/tv/Example")
    media_client = Mock()
    media_client.media.return_value = [
        {"id": 12, "tvdbId": 1234, "title": "Example", "path": media.library_path}
    ]
    media_client.history.return_value = [
        {"seriesId": 12, "downloadId": "A" * 40},
        {"seriesId": 99, "downloadId": "b" * 40},
        {"seriesId": 12, "downloadId": "invalid"},
    ]
    torrents = Mock()
    torrents.list.return_value = [
        {"hash": "a" * 40, "content_path": "/data/torrents/History.mkv"},
        {"hash": "c" * 40, "content_path": "/data/torrents/Example.mkv"},
        {"hash": "d" * 40, "content_path": "/data/audiobooks/Other"},
    ]
    filesystem = Filesystem(data)
    filesystem.assert_mounted = Mock()
    ledger = Ledger(tmp_path / "cleanup.sqlite")
    bootstrap(ledger, {"sonarr": media_client}, torrents, filesystem)
    assert ledger.downloads(media) == [("a" * 40, ""), ("c" * 40, "")]
    assert ledger.pending() == []
    torrents.delete.assert_not_called()


@pytest.mark.parametrize(
    "path",
    ["/data/torrents", "/data/torrents/../media/Film", "/etc/passwd", "relative.mkv"],
)
def test_out_of_scope_download_paths_are_rejected(path):
    with pytest.raises(ValueError):
        validate_download_paths([path], [])


def test_library_root_cannot_be_a_media_target():
    with pytest.raises(ValueError):
        scoped_path("/data/media/tv", "/data/media", 5)


def test_symlink_cannot_redirect_cleanup_outside_download_storage(tmp_path):
    (tmp_path / "torrents").mkdir()
    outside = tmp_path / "media"
    outside.mkdir()
    (tmp_path / "torrents/redirect").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="outside"):
        Filesystem(tmp_path).validate_download("/data/torrents/redirect/film.mkv")


def test_unmounted_drive_blocks_cleanup(tmp_path):
    with pytest.raises(RuntimeError, match="not mounted"):
        Filesystem(tmp_path).assert_mounted()


def test_bootstrap_records_shared_owner_even_when_history_maps_the_torrent(tmp_path):
    data = tmp_path / "data"
    downloads = data / "torrents"
    downloads.mkdir(parents=True)
    (downloads / "Shared.mkv").write_bytes(b"media")
    records = []
    for identifier in (12, 13):
        library = data / f"media/tv/Series{identifier}"
        library.mkdir(parents=True)
        os.link(downloads / "Shared.mkv", library / "Episode.mkv")
        records.append(
            {
                "id": identifier,
                "tvdbId": identifier + 1000,
                "title": f"Series{identifier}",
                "path": f"/data/media/tv/Series{identifier}",
            }
        )
    client = Mock()
    client.media.return_value = records
    client.history.return_value = [{"seriesId": 12, "downloadId": "a" * 40}]
    torrents = Mock()
    torrents.list.return_value = [
        {"hash": "a" * 40, "content_path": "/data/torrents/Shared.mkv"}
    ]
    filesystem = Filesystem(data)
    filesystem.assert_mounted = Mock()
    ledger = Ledger(tmp_path / "cleanup.sqlite")
    bootstrap(ledger, {"sonarr": client}, torrents, filesystem)
    assert len(ledger.owners("a" * 40)) == 2


def load_cleanup_service():
    specification = importlib.util.spec_from_file_location(
        "cleanup_service", Path(__file__).parents[2] / "scripts/cleanup_service.py"
    )
    module = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(module)
    return module


def test_media_api_keys_come_from_the_unarr_configuration(tmp_path):
    keys = {"unarr/sonarr": "a" * 32, "unarr/radarr": "b" * 32, "prowlarr": "c" * 32}
    for directory, key in keys.items():
        configuration = tmp_path / "config" / directory / "config.xml"
        configuration.parent.mkdir(parents=True)
        configuration.write_text(f"<Config><ApiKey>{key}</ApiKey></Config>")
    cleanup_service = load_cleanup_service()
    assert cleanup_service.api_key(tmp_path, "sonarr") == "a" * 32
    assert cleanup_service.api_key(tmp_path, "radarr") == "b" * 32
    assert cleanup_service.api_key(tmp_path, "prowlarr") == "c" * 32


def test_bootstrap_waits_quietly_while_the_download_chain_is_stopped(
    tmp_path, monkeypatch
):
    for directory in ("unarr/sonarr", "unarr/radarr"):
        configuration = tmp_path / "config" / directory / "config.xml"
        configuration.parent.mkdir(parents=True)
        configuration.write_text(f"<Config><ApiKey>{'a' * 32}</ApiKey></Config>")
    (tmp_path / ".env").write_text("ARR_BIND_ADDR=127.0.0.1\n")
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    (credentials / "qbittorrent-password").write_text("password\n")
    monkeypatch.setenv("ARR_CLEANUP_STACK_HOME", str(tmp_path))
    monkeypatch.setenv("CREDENTIALS_DIRECTORY", str(credentials))
    monkeypatch.setenv("STATE_DIRECTORY", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["cleanup_service", "bootstrap"])
    cleanup_service = load_cleanup_service()
    stopped_chain = Mock(side_effect=ConnectionRefusedError)
    monkeypatch.setattr(cleanup_service, "bootstrap", stopped_chain)

    cleanup_service.main()

    stopped_chain.assert_called_once()
