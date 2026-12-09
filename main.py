from fastapi import FastAPI, HTTPException, Query, Body
from fastapi.middleware.cors import CORSMiddleware
import json
import re
import unicodedata
from typing import Any, Optional, Dict, Iterator, List
from datetime import datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen

app = FastAPI(title="Stats Scraper API")

app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_methods=["*"],
    allow_headers=["*"],
)

DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/json",
}

ETIQUETAS_GOL_ANOTADO = {
    "gol",
    "goles",
    "goal",
    "goals",
    "goles anotados",
    "gol anotado",
    "goals scored",
    "goal scored",
}

PALABRAS_EXCLUIDAS_GOL = (
    "conceded",
    "encajad",
    "recibid",
    "against",
    "auto",
    "own",
    "expected",
    "esperad",
    "assist",
    "asist",
    "prevented",
    "evitad",
)

ETIQUETAS_ASISTENCIA = {
    "asistencia",
    "asistencias",
    "assist",
    "assists",
}

PALABRAS_EXCLUIDAS_ASISTENCIA = (
    "expected",
    "esperad",
    "xa",
    "chances",
    "ocasiones",
    "key",
    "clave",
)

ETIQUETAS_ATAJADAS = {
    "atajada",
    "atajadas",
    "salvada",
    "salvadas",
    "salvadas de portero",
    "atajadas de portero",
    "save",
    "saves",
    "goalkeeper saves",
    "gk saves",
}

def _fetch_json_url(url: str, expected_host: Optional[str] = None) -> dict[str, Any]:
    if expected_host is not None:
        parsed_url = urlparse(url)
        if (
            parsed_url.scheme != "https"
            or parsed_url.hostname != expected_host
            or parsed_url.path != "/api/playbyplay/getcomments"
            or parsed_url.port not in (None, 443)
        ):
            raise HTTPException(
                status_code=502,
                detail="Scores devolvió una URL de play-by-play no válida.",
            )
        query_params = parse_qsl(parsed_url.query, keep_blank_values=True)
        query_params = [
            (key, "1" if key == "lang" else value)
            for key, value in query_params
        ]
        if not any(key == "lang" for key, _ in query_params):
            query_params.append(("lang", "1"))
        url = urlunparse(parsed_url._replace(query=urlencode(query_params)))

    request = Request(url, headers=DEFAULT_HEADERS)
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise HTTPException(
            status_code=502,
            detail=f"Scores respondió con HTTP {error.code}.",
        ) from error
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo obtener un JSON válido desde Scores: {error}",
        ) from error

def _fetch_json(url: str, params: dict[str, Any]) -> dict[str, Any]:
    query = urlencode(params)
    return _fetch_json_url(f"{url}?{query}")

def _parse_int(value: Any, default: int = 0) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default

def _extract_name_from_obj(obj: Any) -> Optional[str]:
    if not isinstance(obj, dict):
        return None
    for key in ("name", "shortName", "fullName", "playerName"):
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None

def _build_entity_name_map(*containers: Any) -> dict[str, str]:
    name_map: dict[str, str] = {}

    def _index_collection(col: Any) -> None:
        if isinstance(col, dict):
            for k, v in col.items():
                if isinstance(v, dict):
                    entity_id = v.get("id") or k
                    name = _extract_name_from_obj(v)
                    if entity_id is not None and name:
                        name_map[str(entity_id)] = name
        elif isinstance(col, list):
            for item in col:
                if isinstance(item, dict):
                    entity_id = item.get("id") or item.get("playerId") or item.get("competitorId")
                    name = _extract_name_from_obj(item)
                    if entity_id is not None and name:
                        name_map[str(entity_id)] = name

    for container in containers:
        if not isinstance(container, dict):
            continue
        for key in ("competitors", "players", "athletes", "members"):
            _index_collection(container.get(key))

    return name_map

def _event_text(ev: Dict[str, Any]) -> str:
    event_type = ev.get("eventType")
    event_type_obj = event_type if isinstance(event_type, dict) else {}
    return " ".join(
        str(value or "").lower()
        for value in (
            ev.get("name"),
            ev.get("typeName"),
            ev.get("eventTypeName"),
            ev.get("description"),
            ev.get("text"),
            ev.get("subTypeName"),
            event_type_obj.get("name"),
            event_type_obj.get("subTypeName"),
        )
    )

def _is_own_goal_event(ev: Dict[str, Any]) -> bool:
    texto = _event_text(ev).replace("-", " ")
    return any(
        phrase in texto
        for phrase in (
            "autogol",
            "auto gol",
            "own goal",
            "gol en contra",
            "goal against",
            "gol en propia puerta",
        )
    )

def _is_disallowed_goal_event(ev: Dict[str, Any]) -> bool:
    texto = _event_text(ev).replace("-", " ")
    return any(
        phrase in texto
        for phrase in (
            "gol anulado",
            "gol invalidado",
            "gol cancelado",
            "goal disallowed",
            "disallowed goal",
            "goal canceled",
            "goal cancelled",
            "goal overturned",
            "goal ruled out",
        )
    )

def _is_goal_event(ev: Dict[str, Any]) -> bool:
    texto = _event_text(ev)
    raw_type = ev.get("type")
    event_type = ev.get("eventType")
    event_type_obj = event_type if isinstance(event_type, dict) else {}
    if raw_type is None:
        raw_type = event_type_obj.get("id", event_type)
    ev_type = _parse_int(raw_type, -1)

    tipos_de_gol = {1} if event_type_obj else {1, 2}
    return not _is_own_goal_event(ev) and not _is_disallowed_goal_event(ev) and (
        any(word in texto for word in ("gol", "goal"))
        or ev_type in tipos_de_gol
    )

def _iter_unique_game_events(game: Dict[str, Any]) -> Iterator[Dict[str, Any]]:
    eventos_vistos: set[tuple[str, str]] = set()
    for key in ("events", "incidents", "goalEvents", "goals"):
        raw_events = game.get(key)
        if not isinstance(raw_events, list):
            continue

        for ev in raw_events:
            if not isinstance(ev, dict):
                continue
            event_id = next(
                (ev[k] for k in ("id", "eventId", "incidentId") if ev.get(k) is not None),
                None,
            )
            event_key = (
                ("id", str(event_id))
                if event_id is not None
                else ("data", json.dumps(ev, sort_keys=True, ensure_ascii=False))
            )
            if event_key in eventos_vistos:
                continue
            eventos_vistos.add(event_key)
            yield ev

def _event_player_id(ev: Dict[str, Any]) -> Any:
    player_obj = ev.get("player") if isinstance(ev.get("player"), dict) else {}
    return (
        ev.get("playerId")
        or ev.get("scorerId")
        or player_obj.get("id")
        or ev.get("competitorId")
    )

def _parse_goal_count(value: Any) -> int:
    return _parse_int(str(value).split("(", 1)[0], 0)

def _is_penalty_shootout_event(game: Dict[str, Any], ev: Dict[str, Any]) -> bool:
    stage_id = ev.get("stageId", ev.get("status"))
    stage_name = ""
    stages = game.get("stages")
    if isinstance(stages, list):
        stage_name = next(
            (
                str(stage.get("name") or "").lower()
                for stage in stages
                if isinstance(stage, dict) and str(stage.get("id")) == str(stage_id)
            ),
            "",
        )
    if not stage_name:
        stage_name = str(ev.get("stageName") or "").lower()
    return "penal" in stage_name

def _event_minute(ev: Dict[str, Any]) -> Optional[str]:
    display = ev.get("gameTimeDisplay", ev.get("time"))
    game_time = ev.get("gameTime")
    added_time = _parse_int(ev.get("addedTime"), 0)

    if display is not None and str(display).strip():
        display_text = str(display).strip()
        if added_time <= 0 or "+" in display_text or game_time is None:
            return display_text
    elif game_time is None:
        return None

    try:
        numeric_time = float(game_time)
    except (TypeError, ValueError):
        return str(display).strip() if display is not None and str(display).strip() else None

    minute = str(int(numeric_time)) if numeric_time.is_integer() else str(numeric_time)
    if added_time > 0:
        minute += f"+{added_time}"
    return f"{minute}'"

def _normalize_player_name(name: str) -> str:
    normalized = unicodedata.normalize("NFKD", name.casefold())
    normalized = "".join(
        char for char in normalized if not unicodedata.combining(char)
    )
    return " ".join(re.sub(r"[^\w\s]", " ", normalized).split())

def _player_ids_by_name(game: Dict[str, Any]) -> Dict[str, str]:
    names_by_id = _build_entity_name_map(game)
    ids_by_name: Dict[str, str] = {}
    ambiguous_names: set[str] = set()

    def _add_name(name: str, player_id: str) -> None:
        normalized_name = _normalize_player_name(name)
        if normalized_name in ambiguous_names:
            return
        existing_id = ids_by_name.get(normalized_name)
        if existing_id is not None and existing_id != player_id:
            ids_by_name.pop(normalized_name)
            ambiguous_names.add(normalized_name)
        else:
            ids_by_name[normalized_name] = player_id

    for player_id, name in names_by_id.items():
        _add_name(name, player_id)

    members = game.get("members")
    if isinstance(members, list):
        for member in members:
            if not isinstance(member, dict):
                continue
            player_id = member.get("id") or member.get("playerId")
            if player_id is None:
                continue
            for key in ("name", "shortName", "fullName", "playerName"):
                name = member.get(key)
                if isinstance(name, str) and name.strip():
                    _add_name(name, str(player_id))

    return ids_by_name

def _play_by_play_minute(message: Dict[str, Any]) -> Optional[str]:
    timeline = str(message.get("Timeline") or "").strip()
    if not timeline or "penalty" in timeline.casefold():
        return None
    return timeline if timeline.endswith("'") else f"{timeline}'"

def _minute_sort_key(minute: str) -> int:
    match = re.match(r"^\s*(\d+)(?:\s*\+\s*(\d+))?", minute)
    if not match:
        return -1
    return int(match.group(1)) * 100 + _parse_int(match.group(2), 0)

def _assist_stat_counts_by_player(game: Dict[str, Any]) -> Dict[str, int]:
    stat_names = {
        _parse_int(stat_type.get("id"), -1): str(stat_type.get("name") or "").lower()
        for stat_type in game.get("statTypes", [])
        if isinstance(stat_type, dict) and stat_type.get("id") is not None
    }
    counts: Dict[str, int] = {}

    for side in ("homeCompetitor", "awayCompetitor"):
        competitor = game.get(side)
        if not isinstance(competitor, dict):
            continue
        lineups = competitor.get("lineups")
        if not isinstance(lineups, dict):
            continue
        members = lineups.get("members")
        if not isinstance(members, list):
            continue

        for member in members:
            if not isinstance(member, dict):
                continue
            player = member.get("player") if isinstance(member.get("player"), dict) else member
            player_id = (
                player.get("id")
                or member.get("playerId")
                or member.get("competitorId")
                or member.get("id")
            )
            if player_id is None:
                continue
            stats = member.get("stats")
            if not isinstance(stats, list):
                stats = member.get("statistics", [])

            for item in stats:
                if not isinstance(item, dict):
                    continue
                stat_id = _parse_int(item.get("type", item.get("id")), -1)
                label = stat_names.get(stat_id, str(item.get("name") or "").lower())
                if _es_estadistica_asistencia(label):
                    count = _parse_int(item.get("value"), 0)
                    if count > 0:
                        key = str(player_id)
                        counts[key] = max(counts.get(key, 0), count)

    return counts

def _is_shot_on_target(ev: Dict[str, Any]) -> bool:
    outcome = ev.get("outcome")
    outcome_name = str(outcome.get("name") or "").casefold() if isinstance(outcome, dict) else ""
    outcome_id = _parse_int(outcome.get("id"), -1) if isinstance(outcome, dict) else -1
    return outcome_id in {0, 2} or outcome_name in {
        "goal",
        "saved",
        "gol",
        "atajados",
        "atajado",
    }

def _get_shot_minutes_by_player(
    game: Dict[str, Any],
    on_target: bool = False,
) -> Dict[str, List[str]]:
    chart_events = game.get("chartEvents")
    events = chart_events.get("events") if isinstance(chart_events, dict) else None
    if not isinstance(events, list):
        return {}

    minutes_by_player: Dict[str, List[str]] = {}
    on_target_outcomes = {"goal", "saved"}
    for ev in events:
        if not isinstance(ev, dict):
            continue
        outcome = ev.get("outcome")
        outcome_name = str(outcome.get("name") or "").casefold() if isinstance(outcome, dict) else ""
        outcome_id = _parse_int(outcome.get("id"), -1) if isinstance(outcome, dict) else -1
        if not outcome_name and outcome_id < 0:
            continue
        if on_target and not _is_shot_on_target(ev):
            continue
        if "penalty" in str(ev.get("time") or "").casefold() or _is_penalty_shootout_event(game, ev):
            continue

        player_id = ev.get("playerId")
        minute = _event_minute(ev)
        if player_id is not None and minute is not None:
            minutes_by_player.setdefault(str(player_id), []).append(minute)

    return minutes_by_player

def _get_additional_shot_minutes(
    game: Dict[str, Any],
    player_id: str,
    count: int,
) -> List[str]:
    chart_events = game.get("chartEvents")
    events = chart_events.get("events") if isinstance(chart_events, dict) else None
    if not isinstance(events, list) or count <= 0:
        return []

    candidates: List[tuple[str, bool, float]] = []
    for ev in events:
        if not isinstance(ev, dict) or str(ev.get("playerId")) != player_id:
            continue
        outcome = ev.get("outcome")
        if not isinstance(outcome, dict):
            continue
        outcome_name = str(outcome.get("name") or "").casefold()
        outcome_id = _parse_int(outcome.get("id"), -1)
        if not outcome_name and outcome_id < 0:
            continue
        if _is_shot_on_target(ev):
            continue
        if "penalty" in str(ev.get("time") or "").casefold() or _is_penalty_shootout_event(game, ev):
            continue

        minute = _event_minute(ev)
        if minute is None:
            continue
        try:
            expected_goals = float(ev.get("xg") or 0)
        except (TypeError, ValueError):
            expected_goals = 0.0
        candidates.append((minute, outcome_id == 3, expected_goals))

    candidates.sort(
        key=lambda candidate: (
            not candidate[1],
            -candidate[2],
            _minute_sort_key(candidate[0]),
        )
    )
    return [minute for minute, _, _ in candidates[:count]]

def _get_assist_minutes_by_player(
    game: Dict[str, Any],
    play_by_play: Optional[Dict[str, Any]],
) -> Dict[str, List[str]]:
    minutes_by_player: Dict[str, List[str]] = {}
    direct_minute_counts: Dict[tuple[str, str], int] = {}
    assist_counts_remaining = _assist_stat_counts_by_player(game)
    scorers_by_minute: Dict[str, set[str]] = {}

    for ev in _iter_unique_game_events(game):
        if (
            not _is_goal_event(ev)
            or _is_penalty_shootout_event(game, ev)
            or _is_own_goal_event(ev)
        ):
            continue
        goal_minute = _event_minute(ev)
        scorer_id = _event_player_id(ev)
        if goal_minute is not None and scorer_id is not None:
            scorers_by_minute.setdefault(goal_minute, set()).add(str(scorer_id))

        assist_obj = ev.get("assistPlayer") if isinstance(ev.get("assistPlayer"), dict) else {}
        player_id = (
            ev.get("assisterId")
            or ev.get("assistPlayerId")
            or ev.get("assistId")
            or assist_obj.get("id")
        )
        minute = _event_minute(ev)
        extra_players = ev.get("extraPlayers")
        assister_ids = [str(player_id)] if player_id is not None else []
        if isinstance(extra_players, list):
            assister_ids.extend(
                str(extra_player_id)
                for extra_player_id in extra_players
                if extra_player_id is not None
            )
        if minute is not None:
            for assister_id in dict.fromkeys(assister_ids):
                minutes_by_player.setdefault(assister_id, []).append(minute)
                key = (assister_id, minute)
                direct_minute_counts[key] = direct_minute_counts.get(key, 0) + 1
                if assist_counts_remaining.get(assister_id, 0) > 0:
                    assist_counts_remaining[assister_id] -= 1

    messages = play_by_play.get("Messages") if isinstance(play_by_play, dict) else None
    if not isinstance(messages, list):
        return minutes_by_player

    ids_by_name = _player_ids_by_name(game)
    for message in messages:
        if not isinstance(message, dict):
            continue
        message_type = str(message.get("TypeName") or "").casefold()
        minute = _play_by_play_minute(message)
        if minute is None:
            continue

        if message_type == "assist":
            players = message.get("Players")
            if not isinstance(players, list):
                continue
            for player in players:
                if not isinstance(player, dict):
                    continue
                player_id = (
                    player.get("PID")
                    or player.get("playerId")
                    or player.get("PlayerId")
                    or player.get("id")
                )
                if player_id is None:
                    continue
                player_id = str(player_id)
                key = (player_id, minute)
                if direct_minute_counts.get(key, 0) > 0:
                    direct_minute_counts[key] -= 1
                    continue
                minutes_by_player.setdefault(player_id, []).append(minute)
                if assist_counts_remaining.get(player_id, 0) > 0:
                    assist_counts_remaining[player_id] -= 1
            continue

        if message_type != "goal":
            continue
        comment = str(message.get("Comment") or "")
        match = re.search(r"\bAssisted by\s+(.+?)(?:\s+with\b|[.;]|$)", comment, re.IGNORECASE)
        if match:
            player_id = ids_by_name.get(_normalize_player_name(match.group(1).strip()))
            if player_id is None:
                continue
            key = (player_id, minute)
            if direct_minute_counts.get(key, 0) > 0:
                direct_minute_counts[key] -= 1
                continue
            minutes_by_player.setdefault(player_id, []).append(minute)
            if assist_counts_remaining.get(player_id, 0) > 0:
                assist_counts_remaining[player_id] -= 1
            continue

        normalized_comment = f" {_normalize_player_name(comment)} "
        excluded_scorers = scorers_by_minute.get(minute, set())
        possible_assisters = {
            player_id
            for name, player_id in ids_by_name.items()
            if len(name) >= 4
            and f" {name} " in normalized_comment
            and player_id not in excluded_scorers
            and assist_counts_remaining.get(player_id, 0) > 0
        }
        if len(possible_assisters) == 1:
            player_id = possible_assisters.pop()
            minutes_by_player.setdefault(player_id, []).append(minute)
            assist_counts_remaining[player_id] -= 1

    return minutes_by_player

def _get_save_minutes_by_player(
    game: Dict[str, Any],
    play_by_play: Optional[Dict[str, Any]],
) -> Dict[str, List[str]]:
    messages = play_by_play.get("Messages") if isinstance(play_by_play, dict) else None
    minutes_by_player: Dict[str, List[str]] = {}
    if isinstance(messages, list):
        ids_by_name = _player_ids_by_name(game)
        for message in messages:
            if not isinstance(message, dict):
                continue
            event_type = str(message.get("TypeName") or "").casefold()
            if event_type not in {"attempt saved", "penalty saved"}:
                continue
            if str(message.get("Period") or "") == "5":
                continue
            comment = str(message.get("Comment") or "")
            match = re.search(r"\bsaved\b.*?\bby\s+(.+?)\s*\(", comment, re.IGNORECASE)
            minute = _play_by_play_minute(message)
            if not match or minute is None:
                continue
            player_id = ids_by_name.get(_normalize_player_name(match.group(1).strip()))
            if player_id is not None:
                minutes_by_player.setdefault(player_id, []).append(minute)

    feed_minute_counts: Dict[tuple[str, str], int] = {}
    for player_id, minutes in minutes_by_player.items():
        for minute in minutes:
            key = (player_id, minute)
            feed_minute_counts[key] = feed_minute_counts.get(key, 0) + 1

    chart_events = game.get("chartEvents")
    events = chart_events.get("events") if isinstance(chart_events, dict) else None
    home = game.get("homeCompetitor")
    away = game.get("awayCompetitor")
    if not isinstance(events, list) or not isinstance(home, dict) or not isinstance(away, dict):
        return minutes_by_player

    team_by_number = {
        "1": str(home.get("id")),
        "2": str(away.get("id")),
    }
    goalkeepers_by_team = _get_goalkeepers_by_team(game)

    for event in events:
        if not isinstance(event, dict) or _is_penalty_shootout_event(game, event):
            continue
        outcome = event.get("outcome")
        if not isinstance(outcome, dict) or _parse_int(outcome.get("id"), -1) != 2:
            continue
        shooter_team = team_by_number.get(str(event.get("competitorNum")))
        if shooter_team is None:
            continue
        defending_team = str(away.get("id")) if shooter_team == str(home.get("id")) else str(home.get("id"))
        goalkeepers = goalkeepers_by_team.get(defending_team, [])
        minute = _event_minute(event)
        if len(goalkeepers) != 1 or minute is None:
            continue

        goalkeeper_id = goalkeepers[0]
        key = (goalkeeper_id, minute)
        if feed_minute_counts.get(key, 0) > 0:
            feed_minute_counts[key] -= 1
            continue
        minutes_by_player.setdefault(goalkeeper_id, []).append(minute)

    return minutes_by_player

def _get_goalkeepers_by_team(game: Dict[str, Any]) -> Dict[str, List[str]]:
    goalkeepers_by_team: Dict[str, List[str]] = {}
    for side_key in ("homeCompetitor", "awayCompetitor"):
        side = game.get(side_key)
        if not isinstance(side, dict) or side.get("id") is None:
            continue
        lineups = side.get("lineups")
        members = lineups.get("members") if isinstance(lineups, dict) else None
        if not isinstance(members, list):
            continue
        for member in members:
            if not isinstance(member, dict):
                continue
            position = member.get("position")
            position = position if isinstance(position, dict) else {}
            position_name = " ".join(
                str(position.get(key) or "").lower()
                for key in ("name", "shortName")
            )
            if _parse_int(position.get("id"), -1) != 1 and not any(
                word in position_name for word in ("goalkeeper", "portero", "keeper")
            ):
                continue
            stats = member.get("stats")
            if not isinstance(stats, list):
                stats = member.get("statistics", [])
            minutes_played = 0
            for stat in stats:
                if not isinstance(stat, dict):
                    continue
                if _parse_int(stat.get("type", stat.get("id")), -1) == 30 or str(
                    stat.get("name") or ""
                ).casefold() in {"minutes", "minutos"}:
                    minute_match = re.match(r"\s*(\d+)", str(stat.get("value") or ""))
                    if minute_match:
                        minutes_played = _parse_int(minute_match.group(1), 0)
                    break
            status = str(member.get("statusText") or "").casefold()
            if minutes_played <= 0 and status not in {"starting", "started"}:
                continue

            player = member.get("player") if isinstance(member.get("player"), dict) else member
            player_id = (
                player.get("id")
                or member.get("playerId")
                or member.get("competitorId")
                or member.get("id")
            )
            if player_id is not None:
                goalkeepers_by_team.setdefault(str(side["id"]), []).append(str(player_id))

    return goalkeepers_by_team

def _get_team_shots_on_target(competitor: Dict[str, Any]) -> Optional[int]:
    lineups = competitor.get("lineups")
    members = lineups.get("members") if isinstance(lineups, dict) else None
    if not isinstance(members, list):
        return None

    total = 0
    found_stat = False
    for member in members:
        if not isinstance(member, dict):
            continue
        stats = member.get("stats")
        if not isinstance(stats, list):
            stats = member.get("statistics", [])
        for stat in stats:
            if not isinstance(stat, dict):
                continue
            label = str(stat.get("name") or "").strip().casefold()
            if _parse_int(stat.get("type", stat.get("id")), -1) != 4 and label not in {
                "remates al arco",
                "shots on target",
                "on target",
            }:
                continue
            total += max(0, _parse_int(stat.get("value"), 0))
            found_stat = True
            break

    return total if found_stat else None

def _get_expected_saves_by_goalkeeper(game: Dict[str, Any]) -> Dict[str, int]:
    home = game.get("homeCompetitor")
    away = game.get("awayCompetitor")
    if not isinstance(home, dict) or not isinstance(away, dict):
        return {}
    if any(
        _is_own_goal_event(event) and not _is_penalty_shootout_event(game, event)
        for event in _iter_unique_game_events(game)
    ):
        return {}

    home_shots_on_target = _get_team_shots_on_target(home)
    away_shots_on_target = _get_team_shots_on_target(away)
    goalkeepers_by_team = _get_goalkeepers_by_team(game)
    expected_by_goalkeeper: Dict[str, int] = {}
    for defending_team, attacking_team, shots_on_target in (
        (str(home.get("id")), away, away_shots_on_target),
        (str(away.get("id")), home, home_shots_on_target),
    ):
        goalkeepers = goalkeepers_by_team.get(defending_team, [])
        if len(goalkeepers) != 1 or shots_on_target is None:
            continue
        try:
            goals_scored = int(float(attacking_team.get("score")))
        except (TypeError, ValueError):
            continue
        if goals_scored < 0:
            continue
        expected_by_goalkeeper[goalkeepers[0]] = max(0, shots_on_target - goals_scored)

    return expected_by_goalkeeper

def _get_goal_minutes_by_player(
    game: Dict[str, Any],
    own_goals: bool = False,
) -> Dict[str, List[str]]:
    minutes_by_player: Dict[str, List[str]] = {}

    for ev in _iter_unique_game_events(game):
        if _is_penalty_shootout_event(game, ev):
            continue
        if _is_own_goal_event(ev) != own_goals:
            continue
        if not own_goals and not _is_goal_event(ev):
            continue

        pid = _event_player_id(ev)
        minute = _event_minute(ev)
        if pid is not None and minute is not None:
            minutes_by_player.setdefault(str(pid), []).append(minute)

    return minutes_by_player

def _count_goals_by_player(game: Dict[str, Any]) -> Dict[str, int]:
    """Cuenta goles por ID de jugador revisando las listas de eventos del partido."""
    goles_por_jugador: Dict[str, int] = {}

    for ev in _iter_unique_game_events(game):
        if not _is_goal_event(ev) or _is_penalty_shootout_event(game, ev):
            continue
        pid = _event_player_id(ev)
        if pid is not None:
            pid_str = str(pid)
            goles_por_jugador[pid_str] = goles_por_jugador.get(pid_str, 0) + 1

    return goles_por_jugador

def _count_own_goals_by_player(game: Dict[str, Any]) -> Dict[str, int]:
    autogoles_por_jugador: Dict[str, int] = {}

    for ev in _iter_unique_game_events(game):
        if not _is_own_goal_event(ev) or _is_penalty_shootout_event(game, ev):
            continue
        pid = _event_player_id(ev)
        if pid is not None:
            pid_str = str(pid)
            autogoles_por_jugador[pid_str] = autogoles_por_jugador.get(pid_str, 0) + 1

    return autogoles_por_jugador

def _es_estadistica_gol_anotado(label: str) -> bool:
    limpia = " ".join(label.strip().lower().split())
    if not limpia:
        return False
    if any(palabra in limpia for palabra in PALABRAS_EXCLUIDAS_GOL):
        return False
    return limpia in ETIQUETAS_GOL_ANOTADO

def _es_estadistica_asistencia(label: str) -> bool:
    limpia = " ".join(label.strip().lower().split())
    if not limpia:
        return False
    if any(palabra in limpia for palabra in PALABRAS_EXCLUIDAS_ASISTENCIA):
        return False
    return limpia in ETIQUETAS_ASISTENCIA


def _count_assists_by_player(game: Dict[str, Any]) -> Dict[str, int]:
    """Cuenta asistencias por ID de jugador a partir de eventos de gol si vienen informadas."""
    asistencias_por_jugador: Dict[str, int] = {}

    for key in ("events", "incidents", "goalEvents", "goals"):
        raw_events = game.get(key)
        if not isinstance(raw_events, list):
            continue

        for ev in raw_events:
            if not isinstance(ev, dict):
                continue

            if not _is_goal_event(ev):
                continue

            assist_obj = ev.get("assistPlayer") if isinstance(ev.get("assistPlayer"), dict) else {}
            aid = (
                ev.get("assisterId")
                or ev.get("assistPlayerId")
                or ev.get("assistId")
                or assist_obj.get("id")
            )
            if aid is not None:
                aid_str = str(aid)
                asistencias_por_jugador[aid_str] = asistencias_por_jugador.get(aid_str, 0) + 1

        if asistencias_por_jugador:
            break

    return asistencias_por_jugador

def _es_estadistica_atajadas(label: str) -> bool:
    limpia = " ".join(label.strip().lower().split())
    if not limpia:
        return False
    if limpia in ETIQUETAS_ATAJADAS:
        return True
    return any(k in limpia for k in ("atajad", "salvada", "saves", "goalkeeper save"))

def _extract_players_shots(
    payload: Dict[str, Any],
    game: Dict[str, Any],
    play_by_play: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    entity_names = _build_entity_name_map(payload, game)
    goles_por_evento = _count_goals_by_player(game)
    autogoles_por_evento = _count_own_goals_by_player(game)
    asistencias_por_evento = _count_assists_by_player(game)
    minutos_goles_por_evento = _get_goal_minutes_by_player(game)
    minutos_autogoles_por_evento = _get_goal_minutes_by_player(game, own_goals=True)
    minutos_remates_por_evento = _get_shot_minutes_by_player(game)
    minutos_remates_al_arco_por_evento = _get_shot_minutes_by_player(game, on_target=True)
    minutos_asistencias_por_evento = _get_assist_minutes_by_player(game, play_by_play)
    minutos_atajadas_por_evento = _get_save_minutes_by_player(game, play_by_play)
    atajadas_esperadas_por_portero = _get_expected_saves_by_goalkeeper(game)
    ids_porteros = {
        player_id
        for player_ids in _get_goalkeepers_by_team(game).values()
        for player_id in player_ids
    }

    stat_map: Dict[int, str] = {}
    for stat_type in game.get("statTypes", []):
        stat_id = stat_type.get("id")
        stat_name = (stat_type.get("name") or "").strip().lower()
        if stat_id is not None:
            stat_map[_parse_int(stat_id, -1)] = stat_name

    jugadores: List[Dict[str, Any]] = []

    for side, condicion in (("homeCompetitor", "local"), ("awayCompetitor", "visita")):
        competitor = game.get(side, {})
        equipo = competitor.get("name") or entity_names.get(str(competitor.get("id")))
        lineups = competitor.get("lineups", {})

        members = lineups.get("members")
        if not isinstance(members, list):
            members = []
            for key in ("startingLineup", "bench", "substitutes"):
                sub = lineups.get(key)
                if isinstance(sub, list):
                    members.extend(sub)

        for member in members:
            if not isinstance(member, dict):
                continue

            player_info = member.get("player") if isinstance(member.get("player"), dict) else member
            jugador_id = (
                player_info.get("id")
                or member.get("playerId")
                or member.get("competitorId")
                or member.get("id")
            )

            jugador_nombre = (
                _extract_name_from_obj(player_info)
                or _extract_name_from_obj(member)
                or (entity_names.get(str(jugador_id)) if jugador_id is not None else None)
            )

            remates_totales = 0
            remates_al_arco = 0
            atajadas = 0
            tiene_estadistica_atajadas = False
            tenia_atajadas_positivas = False
            # Parte del conteo de eventos si existe; si no, arranca en 0
            goles = goles_por_evento.get(str(jugador_id), 0) if jugador_id is not None else 0
            autogoles = autogoles_por_evento.get(str(jugador_id), 0) if jugador_id is not None else 0
            asistencias = asistencias_por_evento.get(str(jugador_id), 0) if jugador_id is not None else 0
            minutos_goles = (
                minutos_goles_por_evento.get(str(jugador_id), [])
                if jugador_id is not None
                else []
            )
            minutos_autogoles = (
                minutos_autogoles_por_evento.get(str(jugador_id), [])
                if jugador_id is not None
                else []
            )
            minutos_remates = (
                minutos_remates_por_evento.get(str(jugador_id), [])
                if jugador_id is not None
                else []
            )
            minutos_remates_al_arco = (
                minutos_remates_al_arco_por_evento.get(str(jugador_id), [])
                if jugador_id is not None
                else []
            )
            minutos_asistencias = (
                minutos_asistencias_por_evento.get(str(jugador_id), [])
                if jugador_id is not None
                else []
            )
            minutos_atajadas = (
                minutos_atajadas_por_evento.get(str(jugador_id), [])
                if jugador_id is not None
                else []
            )
            raw_stats = member.get("stats")
            if not isinstance(raw_stats, list):
                raw_stats = member.get("statistics", [])

            for item in raw_stats:
                stat_id = _parse_int(item.get("type", item.get("id")), -1)
                item_name = str(item.get("name") or "").lower()
                label = str(stat_map.get(stat_id, item_name)).lower()
                raw_val = item.get("value", 0)

                if stat_id == 4 or label in {
                    "remates al arco",
                    "shots on target",
                    "on target",
                } or item_name in {
                    "remates al arco",
                    "shots on target",
                    "on target",
                }:
                    remates_al_arco = _parse_int(raw_val, 0)
                elif any(k in label for k in ("total remates", "total shots")) or label in {"remates", "shots"}:
                    remates_totales = _parse_int(raw_val, 0)
                elif _es_estadistica_atajadas(label) and str(jugador_id) in ids_porteros:
                    atajadas = _parse_int(raw_val, 0)
                    tiene_estadistica_atajadas = True
                    tenia_atajadas_positivas = tenia_atajadas_positivas or atajadas > 0
                elif _es_estadistica_gol_anotado(label):
                    goles_stat = _parse_goal_count(raw_val)
                    if goles_por_evento.get(str(jugador_id), 0) > 0:
                        goles = goles_por_evento[str(jugador_id)]
                    else:
                        goles = goles_stat
                elif _es_estadistica_asistencia(label):
                    asistencias_stat = _parse_int(raw_val, 0)
                    if asistencias_por_evento.get(str(jugador_id), 0) > 0:
                        asistencias = asistencias_por_evento[str(jugador_id)]
                    else:
                        asistencias = asistencias_stat

            if jugador_id is not None and remates_al_arco > len(minutos_remates_al_arco):
                minutos_remates_al_arco.extend(
                    _get_additional_shot_minutes(
                        game,
                        str(jugador_id),
                        remates_al_arco - len(minutos_remates_al_arco),
                    )
                )

            for minute_list in (
                minutos_goles,
                minutos_autogoles,
                minutos_remates,
                minutos_remates_al_arco,
                minutos_asistencias,
                minutos_atajadas,
            ):
                minute_list.sort(key=_minute_sort_key)

            if minutos_atajadas:
                atajadas = len(minutos_atajadas)
            elif jugador_id is not None and tiene_estadistica_atajadas:
                atajadas_esperadas = atajadas_esperadas_por_portero.get(str(jugador_id))
                if atajadas_esperadas is not None:
                    atajadas = atajadas_esperadas

            if (
                remates_al_arco > 0
                or remates_totales > 0
                or goles > 0
                or asistencias > 0
                or atajadas > 0
                or tenia_atajadas_positivas
                or autogoles > 0
                or minutos_remates
                or minutos_remates_al_arco
                or minutos_goles
                or minutos_asistencias
                or minutos_atajadas
                or minutos_autogoles
            ):
                jugadores.append({
                    "jugador": jugador_nombre,
                    "equipo": equipo,
                    "condicion": condicion,
                    "remates_totales": remates_totales,
                    "minutos_remates_totales": minutos_remates,
                    "remates_al_arco": remates_al_arco,
                    "minutos_remates_al_arco": minutos_remates_al_arco,
                    "goles": goles,
                    "minutos_goles": minutos_goles,
                    "asistencias": asistencias,
                    "minutos_asistencias": minutos_asistencias,
                    "atajadas": atajadas,
                    "minutos_atajadas": minutos_atajadas,
                    "autogoles": autogoles,
                    "minutos_autogoles": minutos_autogoles
                })

    return jugadores

@app.get("/api/jsonScrap")
def get_json_match_stats(games: str = Query(..., description="ID del partido")):
    """Obtiene directamente las estadísticas JSON de un partido."""
    endpoint = "https://webws.365scores.com/web/game/stats/"
    query = urlencode({
        "appTypeId": 5,
        "langId": 29,
        "timezoneName": "America/Lima",
        "userCountryId": 112,
        "games": games,
    })
    request = Request(
        f"{endpoint}?{query}",
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
    )

    try:
        with urlopen(request, timeout=15) as response:
            jsonResult = json.loads(response.read().decode("utf-8"))

            games_data = jsonResult.get("games", [])
            if isinstance(games_data, list):
                game = games_data[0] if games_data else {}
            elif isinstance(games_data, dict):
                game = games_data
            else:
                game = {}

            home_competitor_id = game.get("homeCompetitor", {}).get("id")
            away_competitor_id = game.get("awayCompetitor", {}).get("id")
            local = {}
            visita = {}

            local["score"] = game.get("homeCompetitor", {}).get("score")
            visita["score"] = game.get("awayCompetitor", {}).get("score")

            fechaCompleta = game.get("startTime")
            fecha = None
            hora = None

            if fechaCompleta:
                fecha_ajustada = datetime.fromisoformat(fechaCompleta) - timedelta(hours=5)
                fecha = fecha_ajustada.date().isoformat()
                hora = fecha_ajustada.time().isoformat()

            statistic_fields = {
                "Posesión": "posesion",
                "Goles esperados": "goles_esperados",
                "Total Remates" : "total_remates",
                "Remates al arco" : "remates_al_arco",
                "Grandes chances" : "grandes_chances",
                "Saques de Esquina" : "saques_de_esquina",
                "Salvadas de Portero" : "salvadas_de_portero",
                "Faltas" : "faltas",
                "Faltas recibidas" : "faltas_recibidas",
                "Tarjetas Amarillas" : "tarjetas_amarillas",
                "Tarjetas Rojas" : "tarjetas_rojas",
                "Pases completados" : "pases_completados",
                "Pases en el propio campo" : "pases_en_el_campo_propio",
                "Pases en el campo contrario" : "pases_en_el_campo_contrario"
            }

            for field_name in statistic_fields.values():
                local[field_name] = "-1"
                visita[field_name] = "-1"

            for statistic in jsonResult.get("statistics", []):
                field_name = statistic_fields.get(statistic.get("name"))
                if field_name is None:
                    continue

                competitor_id = statistic.get("competitorId")
                value = statistic.get("value", "-1")
                if field_name == "posesion":
                    value = str(value).replace("%", "").strip()

                if competitor_id == home_competitor_id:
                    local[field_name] = value
                elif competitor_id == away_competitor_id:
                    visita[field_name] = value

            result = {}
            result["local"] = local
            result["visita"] = visita
            result["fecha"] = fecha
            result["hora"] = hora
            result["estadio"] = game.get("venue", {}).get("name")

            return result
    except HTTPError as error:
        raise HTTPException(
            status_code=502,
            detail=f"Scores respondió con HTTP {error.code}.",
        ) from error
    except (URLError, TimeoutError, json.JSONDecodeError) as error:
        raise HTTPException(
            status_code=502,
            detail=f"No se pudo obtener un JSON válido desde Scores: {error}",
        ) from error

@app.get("/api/playerShots")
def get_player_shots(game_id: str = Query(..., description="ID del partido en 365Scores")):
    """Obtiene remates totales y al arco por jugador desde la ficha del partido."""
    payload = _fetch_json(
        "https://webws.365scores.com/web/game/",
        {
            "appTypeId": 5,
            "langId": 29,
            "timezoneName": "America/Lima",
            "userCountryId": 112,
            "gameId": game_id,
        },
    )

    game = payload.get("game")
    if not isinstance(game, dict):
        games_list = payload.get("games")
        game = games_list[0] if isinstance(games_list, list) and games_list else {}

    play_by_play = None
    play_by_play_data = game.get("playByPlay")
    feed_url = play_by_play_data.get("feedURL") if isinstance(play_by_play_data, dict) else None
    if isinstance(feed_url, str) and feed_url.strip():
        play_by_play = _fetch_json_url(
            feed_url,
            expected_host="pbpgenerator.365scores.com",
        )

    jugadores = _extract_players_shots(payload, game, play_by_play)

    return {
        "total_jugadores": len(jugadores),
        "jugadores": jugadores,
    }

@app.get("/health")
def health():
    return {"status": "alive"}