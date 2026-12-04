import pytest

from app import riot


def test_product_for_known_riot_exes():
    assert riot.riot_product_for("C:\\x\\Game\\League of Legends.exe") == "league_of_legends"
    assert riot.riot_product_for("D:\\LeagueClient.exe") == "league_of_legends"
    assert riot.riot_product_for("C:\\VALORANT.exe") == "valorant"
    assert riot.riot_product_for("C:\\g\\VALORANT-Win64-Shipping.exe") == "valorant"


def test_product_for_non_riot_exe_is_none():
    assert riot.riot_product_for("C:\\Games\\Hades\\Hades.exe") is None
    assert riot.riot_product_for(None) is None


def test_find_client_beside_game_under_riot_games_root():
    exe = "C:\\RiotTest\\Riot Games\\League of Legends\\Game\\League of Legends.exe"
    client = "C:\\RiotTest\\Riot Games\\Riot Client\\RiotClientServices.exe"
    found = riot.find_riot_client(exe, exists=lambda p: p == client)
    assert found == client


def test_find_client_falls_back_to_standard_location():
    std = "C:\\Riot Games\\Riot Client\\RiotClientServices.exe"
    found = riot.find_riot_client("D:\\weird\\League of Legends.exe",
                                  exists=lambda p: p == std)
    assert found == std


def test_launch_command_builds_client_argv():
    exe = "C:\\Riot Games\\League of Legends\\Game\\League of Legends.exe"
    client = "C:\\Riot Games\\Riot Client\\RiotClientServices.exe"
    argv, cwd = riot.riot_launch_command(exe, exists=lambda p: p == client)
    assert argv == [client, "--launch-product=league_of_legends",
                    "--launch-patchline=live"]
    assert cwd == "C:\\Riot Games\\Riot Client"


def test_launch_command_none_for_non_riot_game():
    assert riot.riot_launch_command("C:\\Games\\Hades\\Hades.exe",
                                    exists=lambda p: True) is None


def test_launch_command_raises_when_client_missing():
    with pytest.raises(FileNotFoundError):
        riot.riot_launch_command("C:\\x\\League of Legends.exe",
                                 exists=lambda p: False)
