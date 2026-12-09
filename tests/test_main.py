import unittest

from main import _count_goals_by_player, _extract_players_shots


class CountGoalsByPlayerTests(unittest.TestCase):
    def test_does_not_count_disallowed_goal(self):
        game = {
            "events": [
                {
                    "playerId": 10,
                    "eventType": {"id": 11, "name": "Gol anulado"},
                }
            ]
        }

        self.assertEqual(_count_goals_by_player(game), {})

    def test_does_not_count_missed_penalty_as_goal(self):
        game = {
            "events": [
                {
                    "playerId": 10,
                    "eventType": {"id": 6, "name": "Penalty Miss"},
                }
            ],
            "homeCompetitor": {"id": 30, "name": "Home", "lineups": {"members": []}},
            "awayCompetitor": {
                "id": 20,
                "name": "Away",
                "lineups": {
                    "members": [
                        {
                            "id": 10,
                            "name": "Player",
                            "stats": [
                                {"type": 27, "name": "Goles", "value": "0"},
                                {"type": 3, "name": "Total Remates", "value": "2"},
                            ],
                        }
                    ]
                },
            },
        }

        players = _extract_players_shots({}, game)

        self.assertEqual(len(players), 1)
        self.assertEqual(players[0]["goles"], 0)

    def test_counts_penalty_goal_from_another_event_list(self):
        game = {
            "events": [
                {"id": 1, "typeName": "Goal", "playerId": 10},
            ],
            "incidents": [
                {"id": 1, "typeName": "Goal", "playerId": 10},
                {"id": 2, "typeName": "Penalty Goal", "playerId": 10},
            ],
        }

        self.assertEqual(_count_goals_by_player(game), {"10": 2})

    def test_extracts_goal_minutes_and_excludes_penalty_shootout(self):
        game = {
            "stages": [{"id": 11, "name": "Penalties"}],
            "events": [
                {
                    "playerId": 10,
                    "stageId": 9,
                    "gameTime": 43,
                    "gameTimeDisplay": "43'",
                    "eventType": {"id": 1, "name": "Goal"},
                },
                {
                    "playerId": 10,
                    "stageId": 11,
                    "gameTime": 121,
                    "gameTimeDisplay": "1",
                    "eventType": {"id": 1, "name": "Goal"},
                },
            ],
            "homeCompetitor": {"id": 30, "name": "Home", "lineups": {"members": []}},
            "awayCompetitor": {
                "id": 20,
                "name": "Away",
                "lineups": {
                    "members": [
                        {"id": 10, "name": "Scorer", "stats": []},
                    ]
                },
            },
        }

        players = _extract_players_shots({}, game)

        self.assertEqual(len(players), 1)
        self.assertEqual(players[0]["goles"], 1)
        self.assertEqual(players[0]["minutos_goles"], ["43'"])

    def test_formats_added_time_when_event_display_is_missing(self):
        game = {
            "events": [
                {
                    "playerId": 10,
                    "gameTime": 90,
                    "addedTime": 3,
                    "eventType": {"id": 1, "name": "Goal"},
                }
            ],
            "homeCompetitor": {"id": 30, "name": "Home", "lineups": {"members": []}},
            "awayCompetitor": {
                "id": 20,
                "name": "Away",
                "lineups": {
                    "members": [
                        {"id": 10, "name": "Scorer", "stats": []},
                    ]
                },
            },
        }

        players = _extract_players_shots({}, game)

        self.assertEqual(players[0]["minutos_goles"], ["90+3'"])

    def test_extracts_shot_assist_and_save_minutes(self):
        game = {
            "members": [
                {"id": 10, "name": "Shooter"},
                {"id": 20, "name": "Assist Player"},
                {"id": 30, "name": "Keeper"},
                {"id": 40, "name": "Scorer"},
            ],
            "stages": [{"id": 11, "name": "Penalties"}],
            "events": [
                {
                    "playerId": 10,
                    "gameTimeDisplay": "43'",
                    "eventType": {"id": 1, "name": "Goal"},
                },
                {
                    "playerId": 40,
                    "gameTimeDisplay": "61'",
                    "eventType": {"id": 1, "name": "Goal"},
                },
            ],
            "chartEvents": {
                "events": [
                    {
                        "playerId": 10,
                        "time": "12'",
                        "outcome": {"id": 1, "name": "Fallado"},
                    },
                    {
                        "playerId": 10,
                        "time": "18'",
                        "outcome": {"id": 2, "name": "Atajado"},
                    },
                    {
                        "playerId": 10,
                        "time": "20'",
                        "outcome": {"id": 4, "name": "Bloqueado"},
                    },
                    {
                        "playerId": 10,
                        "competitorNum": 1,
                        "time": "57'",
                        "outcome": {"id": 2, "name": "Atajado"},
                    },
                    {
                        "playerId": 10,
                        "time": "Penalty 1",
                        "status": 11,
                        "outcome": {"id": 0, "name": "Gol"},
                    },
                ]
            },
            "homeCompetitor": {
                "id": 1,
                "name": "Home",
                "lineups": {
                    "members": [
                        {
                            "id": 10,
                            "name": "Shooter",
                            "stats": [
                                {"type": 3, "name": "Total Shots", "value": "3"},
                                {"type": 4, "name": "Shots On Target", "value": "1"},
                            ],
                        },
                        {
                            "id": 20,
                            "name": "Assist Player",
                            "stats": [{"type": 26, "name": "Assists", "value": "2"}],
                        },
                        {
                            "id": 40,
                            "name": "Scorer",
                            "stats": [],
                        },
                    ]
                },
            },
            "awayCompetitor": {
                "id": 2,
                "name": "Away",
                "lineups": {
                    "members": [
                        {
                            "id": 30,
                            "name": "Keeper",
                            "position": {"id": 1, "name": "Portero"},
                            "statusText": "Starting",
                            "stats": [
                                {"type": 23, "name": "Goalkeeper Saves", "value": "1"},
                            ],
                        }
                    ]
                },
            },
        }
        play_by_play = {
            "Messages": [
                {
                    "TypeName": "goal",
                    "Timeline": "43",
                    "Comment": "Goal! Assisted by Assist Player.",
                },
                {
                    "TypeName": "goal",
                    "Timeline": "61",
                    "Comment": "Goal! Assist Player picks out Scorer.",
                },
                {
                    "TypeName": "attempt saved",
                    "Timeline": "55",
                    "Comment": "Attempt saved by Keeper (Away).",
                },
                {
                    "TypeName": "penalty saved",
                    "Timeline": "60",
                    "Period": "2",
                    "Comment": "Penalty saved by Keeper (Away).",
                },
                {
                    "TypeName": "penalty saved",
                    "Timeline": "1",
                    "Period": "5",
                    "Comment": "Penalty saved by Keeper (Away).",
                },
            ]
        }

        players = _extract_players_shots({}, game, play_by_play)
        players_by_name = {player["jugador"]: player for player in players}

        self.assertEqual(
            players_by_name["Shooter"]["minutos_remates_totales"],
            ["12'", "18'", "20'", "57'"],
        )
        self.assertEqual(
            players_by_name["Shooter"]["minutos_remates_al_arco"],
            ["18'", "57'"],
        )
        self.assertEqual(
            players_by_name["Assist Player"]["minutos_asistencias"],
            ["43'", "61'"],
        )
        self.assertEqual(
            players_by_name["Keeper"]["minutos_atajadas"],
            ["55'", "57'", "60'"],
        )
        self.assertEqual(players_by_name["Keeper"]["atajadas"], 3)

    def test_extracts_assist_minute_from_play_by_play_assist_message(self):
        game = {
            "homeCompetitor": {
                "name": "Home",
                "lineups": {
                    "members": [
                        {
                            "id": 10,
                            "name": "Quinten Timber",
                            "stats": [
                                {"type": 26, "name": "Asistencias", "value": "1"},
                            ],
                        }
                    ]
                },
            },
            "awayCompetitor": {"name": "Away", "lineups": {"members": []}},
        }
        play_by_play = {
            "Messages": [
                {
                    "TypeName": "assist",
                    "Timeline": "90",
                    "Players": [{"PID": 10, "PlayerName": "Quinten Timber"}],
                }
            ]
        }

        players = _extract_players_shots({}, game, play_by_play)

        self.assertEqual(players[0]["asistencias"], 1)
        self.assertEqual(players[0]["minutos_asistencias"], ["90'"])

    def test_extracts_assist_minutes_from_goal_extra_players(self):
        game = {
            "events": [
                {
                    "playerId": 100,
                    "extraPlayers": [10],
                    "gameTime": 90,
                    "addedTime": 0,
                    "gameTimeDisplay": "90'",
                    "eventType": {"id": 1, "name": "Goal"},
                },
                {
                    "playerId": 101,
                    "extraPlayers": [20],
                    "gameTime": 90,
                    "addedTime": 3,
                    "gameTimeDisplay": "90'",
                    "eventType": {"id": 1, "name": "Goal"},
                },
            ],
            "homeCompetitor": {
                "name": "Home",
                "lineups": {
                    "members": [
                        {
                            "id": 10,
                            "name": "Dusan Vlahovic",
                            "stats": [
                                {"type": 26, "name": "Assists", "value": "1"},
                            ],
                        },
                        {
                            "id": 20,
                            "name": "Victor Maranhao",
                            "stats": [
                                {"type": 26, "name": "Assists", "value": "1"},
                            ],
                        },
                    ]
                },
            },
            "awayCompetitor": {"name": "Away", "lineups": {"members": []}},
        }

        players = _extract_players_shots({}, game)
        players_by_name = {player["jugador"]: player for player in players}

        self.assertEqual(players_by_name["Dusan Vlahovic"]["minutos_asistencias"], ["90'"])
        self.assertEqual(players_by_name["Victor Maranhao"]["minutos_asistencias"], ["90+3'"])

    def test_reconciles_save_count_with_opponent_shots_on_target_when_minutes_are_missing(self):
        game = {
            "homeCompetitor": {
                "id": 1,
                "name": "Home",
                "score": 0,
                "lineups": {
                    "members": [
                        {
                            "id": 10,
                            "name": "Everson",
                            "position": {"id": 1, "name": "Goalkeeper"},
                            "statusText": "Starting",
                            "stats": [
                                {"type": 23, "name": "Goalkeeper Saves", "value": "2"},
                            ],
                        }
                    ]
                },
            },
            "awayCompetitor": {
                "id": 2,
                "name": "Away",
                "score": 2,
                "lineups": {
                    "members": [
                        {
                            "id": 20,
                            "name": "Scorer One",
                            "stats": [
                                {"type": 4, "name": "Shots on target", "value": "1"},
                            ],
                        },
                        {
                            "id": 21,
                            "name": "Scorer Two",
                            "stats": [
                                {"type": 4, "name": "Shots on target", "value": "1"},
                            ],
                        },
                    ]
                },
            },
        }

        players = _extract_players_shots({}, game)
        everson = next(player for player in players if player["jugador"] == "Everson")

        self.assertEqual(everson["atajadas"], 0)
        self.assertEqual(everson["minutos_atajadas"], [])

    def test_ignores_goalkeeper_saves_stat_for_outfield_players(self):
        game = {
            "members": [
                {"id": 10, "name": "Goalkeeper"},
                {"id": 11, "name": "Outfield Player"},
            ],
            "statTypes": [{"id": 23, "name": "Salvadas de Portero"}],
            "homeCompetitor": {
                "id": 1,
                "name": "Home",
                "score": 0,
                "lineups": {
                    "members": [
                        {
                            "id": 10,
                            "name": "Goalkeeper",
                            "position": {"id": 1, "name": "Goalkeeper"},
                            "statusText": "Starting",
                            "stats": [
                                {"type": 30, "value": "90'"},
                                {"type": 23, "value": "5"},
                            ],
                        },
                        {
                            "id": 11,
                            "name": "Outfield Player",
                            "position": {"id": 2, "name": "Defender"},
                            "statusText": "Starting",
                            "stats": [
                                {"type": 23, "value": "4"},
                                {"type": 3, "name": "Total Shots", "value": "2"},
                            ],
                        },
                    ]
                },
            },
            "awayCompetitor": {
                "id": 2,
                "name": "Away",
                "score": 0,
                "lineups": {
                    "members": [
                        {
                            "id": 20,
                            "name": "Shooter",
                            "stats": [{"type": 4, "name": "Shots on target", "value": "5"}],
                        }
                    ]
                },
            },
        }

        players = _extract_players_shots({}, game)
        players_by_name = {player["jugador"]: player for player in players}

        self.assertEqual(players_by_name["Outfield Player"]["atajadas"], 0)
        self.assertEqual(players_by_name["Goalkeeper"]["atajadas"], 5)

        play_by_play = {
            "Messages": [
                {
                    "TypeName": "attempt saved",
                    "Timeline": "68",
                    "Comment": "Attempt saved by Outfield Player (Home).",
                }
            ]
        }
        players_with_event = _extract_players_shots({}, game, play_by_play)
        outfield_player_with_event = next(
            player for player in players_with_event if player["jugador"] == "Outfield Player"
        )

        self.assertEqual(outfield_player_with_event["atajadas"], 1)
        self.assertEqual(outfield_player_with_event["minutos_atajadas"], ["68'"])

    def test_fills_missing_shot_on_target_minutes_from_shot_chart(self):
        game = {
            "chartEvents": {
                "events": [
                    {"playerId": 10, "time": "8'", "xg": "0.12", "outcome": {"id": 3, "name": "Poste"}},
                    {"playerId": 10, "time": "9'", "xg": "0.04", "outcome": {"id": 2, "name": "Atajado"}},
                    {"playerId": 10, "time": "69'", "xg": "0.20", "outcome": {"id": 4, "name": "Bloqueado"}},
                    {"playerId": 10, "time": "77'", "xg": "0.09", "outcome": {"id": 1, "name": "Fallado"}},
                    {"playerId": 20, "time": "85'", "xg": "0.03", "outcome": {"id": 4, "name": "Bloqueado"}},
                    {"playerId": 20, "time": "90'", "xg": "0.24", "outcome": {"id": 4, "name": "Bloqueado"}},
                    {"playerId": 30, "time": "8'", "xg": "0.31", "outcome": {"id": 4, "name": "Bloqueado"}},
                ]
            },
            "homeCompetitor": {
                "name": "Home",
                "lineups": {
                    "members": [
                        {
                            "id": 10,
                            "name": "Harry Maguire",
                            "stats": [{"type": 4, "name": "Remates al arco", "value": "2"}],
                        },
                        {
                            "id": 20,
                            "name": "Matheus Cunha",
                            "stats": [{"type": 4, "name": "Remates al arco", "value": "1"}],
                        },
                        {
                            "id": 30,
                            "name": "Amad Diallo",
                            "stats": [{"type": 4, "name": "Remates al arco", "value": "1"}],
                        },
                    ]
                },
            },
            "awayCompetitor": {"name": "Away", "lineups": {"members": []}},
        }

        players = _extract_players_shots({}, game)
        players_by_name = {player["jugador"]: player for player in players}

        self.assertEqual(players_by_name["Harry Maguire"]["minutos_remates_al_arco"], ["8'", "9'"])
        self.assertEqual(players_by_name["Matheus Cunha"]["minutos_remates_al_arco"], ["90'"])
        self.assertEqual(players_by_name["Amad Diallo"]["minutos_remates_al_arco"], ["8'"])

    def test_extracts_penalty_goal_from_nested_365scores_event(self):
        game = {
            "events": [
                {
                    "playerId": 10,
                    "competitorId": 20,
                    "eventType": {
                        "id": 1,
                        "name": "Gol",
                        "subTypeName": "Penal",
                    },
                }
            ],
            "homeCompetitor": {"id": 30, "name": "Home", "lineups": {"members": []}},
            "awayCompetitor": {
                "id": 20,
                "name": "Away",
                "lineups": {
                    "members": [
                        {
                            "id": 10,
                            "name": "Harvey Barnes",
                            "stats": [
                                {"type": 27, "name": "Goles", "value": "1(1Pen)"},
                            ],
                        }
                    ]
                },
            },
        }

        players = _extract_players_shots({}, game)

        self.assertEqual(players[0]["jugador"], "Harvey Barnes")
        self.assertEqual(players[0]["goles"], 1)

    def test_parses_penalty_count_from_goal_stat_value(self):
        game = {
            "homeCompetitor": {"id": 30, "name": "Home", "lineups": {"members": []}},
            "awayCompetitor": {
                "id": 20,
                "name": "Away",
                "lineups": {
                    "members": [
                        {
                            "id": 10,
                            "name": "Harvey Barnes",
                            "stats": [
                                {"type": 27, "name": "Goles", "value": "1(1Pen)"},
                            ],
                        }
                    ]
                },
            },
        }

        players = _extract_players_shots({}, game)

        self.assertEqual(players[0]["goles"], 1)

    def test_does_not_count_nested_yellow_card_as_goal(self):
        game = {
            "events": [
                {
                    "playerId": 10,
                    "eventType": {"id": 2, "name": "Tarjeta amarilla"},
                }
            ]
        }

        self.assertEqual(_count_goals_by_player(game), {})

    def test_extracts_own_goal_in_separate_field_without_double_counting(self):
        own_goal_event = {
            "id": 25,
            "playerId": 10,
            "gameTimeDisplay": "37'",
            "eventType": {
                "id": 1,
                "name": "Gol",
                "subTypeName": "Autogol",
            },
        }
        game = {
            "events": [own_goal_event],
            "incidents": [own_goal_event],
            "homeCompetitor": {"id": 30, "name": "Home", "lineups": {"members": []}},
            "awayCompetitor": {
                "id": 20,
                "name": "Away",
                "lineups": {
                    "members": [
                        {"id": 10, "name": "Scorer", "stats": []},
                    ]
                },
            },
        }

        players = _extract_players_shots({}, game)

        self.assertEqual(len(players), 1)
        self.assertEqual(players[0]["goles"], 0)
        self.assertEqual(players[0]["autogoles"], 1)
        self.assertEqual(players[0]["minutos_autogoles"], ["37'"])

    def test_classifies_goal_against_subtype_as_own_goal(self):
        game = {
            "events": [
                {
                    "playerId": 10,
                    "eventType": {
                        "id": 1,
                        "name": "Gol",
                        "subTypeId": 2,
                        "subTypeName": "Gol en contra",
                    },
                }
            ],
            "homeCompetitor": {"id": 30, "name": "Home", "lineups": {"members": []}},
            "awayCompetitor": {
                "id": 20,
                "name": "Away",
                "lineups": {
                    "members": [
                        {"id": 10, "name": "Jeremy Frimpong", "stats": []},
                    ]
                },
            },
        }

        players = _extract_players_shots({}, game)

        self.assertEqual(len(players), 1)
        self.assertEqual(players[0]["jugador"], "Jeremy Frimpong")
        self.assertEqual(players[0]["goles"], 0)
        self.assertEqual(players[0]["autogoles"], 1)


if __name__ == "__main__":
    unittest.main()
