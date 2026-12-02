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
