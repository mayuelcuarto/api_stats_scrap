from fastapi import FastAPI, HTTPException, Query, Body
from fastapi.middleware.cors import CORSMiddleware
import json
from typing import Any, Optional, Dict, Iterator, List
from datetime import datetime, timedelta
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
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

def _fetch_json(url: str, params: dict[str, Any]) -> dict[str, Any]:
    query = urlencode(params)
    request = Request(f"{url}?{query}", headers=DEFAULT_HEADERS)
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

def _count_goals_by_player(game: Dict[str, Any]) -> Dict[str, int]:
    """Cuenta goles por ID de jugador revisando las listas de eventos del partido."""
    goles_por_jugador: Dict[str, int] = {}

    for ev in _iter_unique_game_events(game):
        if not _is_goal_event(ev):
            continue
        pid = _event_player_id(ev)
        if pid is not None:
            pid_str = str(pid)
            goles_por_jugador[pid_str] = goles_por_jugador.get(pid_str, 0) + 1

    return goles_por_jugador

def _count_own_goals_by_player(game: Dict[str, Any]) -> Dict[str, int]:
    autogoles_por_jugador: Dict[str, int] = {}

    for ev in _iter_unique_game_events(game):
        if not _is_own_goal_event(ev):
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

def _extract_players_shots(payload: Dict[str, Any], game: Dict[str, Any]) -> List[Dict[str, Any]]:
    entity_names = _build_entity_name_map(payload, game)
    goles_por_evento = _count_goals_by_player(game)
    autogoles_por_evento = _count_own_goals_by_player(game)
    asistencias_por_evento = _count_assists_by_player(game)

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
            # Parte del conteo de eventos si existe; si no, arranca en 0
            goles = goles_por_evento.get(str(jugador_id), 0) if jugador_id is not None else 0
            autogoles = autogoles_por_evento.get(str(jugador_id), 0) if jugador_id is not None else 0
            asistencias = asistencias_por_evento.get(str(jugador_id), 0) if jugador_id is not None else 0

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
                elif _es_estadistica_atajadas(label):
                    atajadas = _parse_int(raw_val, 0)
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

            if remates_al_arco > 0 or remates_totales > 0 or goles > 0 or asistencias > 0 or atajadas > 0 or autogoles > 0:
                jugadores.append({
                    "jugador": jugador_nombre,
                    "equipo": equipo,
                    "condicion": condicion,
                    "remates_totales": remates_totales,
                    "remates_al_arco": remates_al_arco,
                    "goles": goles,
                    "asistencias": asistencias,
                    "atajadas": atajadas,
                    "autogoles": autogoles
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

    jugadores = _extract_players_shots(payload, game)

    return {
        "total_jugadores": len(jugadores),
        "jugadores": jugadores,
    }

@app.get("/health")
def health():
    return {"status": "alive"}