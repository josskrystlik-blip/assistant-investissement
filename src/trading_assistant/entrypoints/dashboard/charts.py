"""Graphiques. Les flottants ne servent qu'à placer les traits ; les textes viennent des montants.

Couleurs vérifiées pour le daltonisme sur les deux fonds. Une série garde toujours la sienne.
"""

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import altair as alt
import streamlit as st

type Point = tuple[date, float | None, str]  # jour, hauteur, valeur écrite

SERIES_COLOURS = {
    "light": ("#257de0", "#f47230", "#00b894"),
    "dark": ("#338ced", "#e76624", "#00a888"),
}
_LOSS = {"light": "#dc3c3d", "dark": "#eb6263"}
_HEIGHT = 300
_BAR = 20
_STEP = 36
_LOCALE: Any = {
    "number": {"decimal": ",", "thousands": "\u202f", "grouping": [3], "currency": ["", "\u00a0€"]},
    "time": {
        "dateTime": "%d/%m/%Y %H:%M",
        "date": "%d/%m/%Y",
        "time": "%H:%M",
        "periods": ["", ""],
        "days": "dimanche lundi mardi mercredi jeudi vendredi samedi".split(),
        "shortDays": "dim. lun. mar. mer. jeu. ven. sam.".split(),
        "months": "janvier février mars avril mai juin juillet août septembre octobre novembre"
        " décembre".split(),
        "shortMonths": "janv. févr. mars avr. mai juin juil. août sept. oct. nov. déc.".split(),
    },
}


def _data(rows: Sequence[Mapping[str, object]]) -> alt.Data:
    return alt.Data(values=list(rows))  # type: ignore[no-untyped-call]


def _mode() -> str:
    return "dark" if st.context.theme.type == "dark" else "light"


def _show(chart: alt.LayerChart | alt.FacetChart, description: str) -> None:
    # Le menu de Vega propose d'envoyer les données à un site externe : il est retiré.
    finished = chart.configure(locale=_LOCALE).properties(
        usermeta={"embedOptions": {"actions": False}}
    )
    st.altair_chart(finished, width="stretch", alt=description)


def lines(series: Mapping[str, Sequence[Point]], description: str, *, unit: str) -> None:
    """Une valeur inconnue interrompt le trait ; elle n'est jamais reliée."""
    names = list(series)
    long: list[dict[str, object]] = []
    wide: dict[str, dict[str, str]] = {}
    for name, points in series.items():
        for day, height, text in points:
            shown = day.isoformat()
            long.append({"jour": shown, "série": name, "valeur": height})
            wide.setdefault(shown, {"jour": shown, **dict.fromkeys(names, "inconnu")})[name] = text
    x = alt.X("jour:T", title=None, axis=alt.Axis(grid=False, tickCount=6, format="%d %b %y"))
    drawn = (
        alt.Chart(_data(long))
        .mark_line(strokeWidth=2, strokeCap="round", strokeJoin="round")
        .encode(
            x=x,
            y=alt.Y(
                "valeur:Q", title=unit, scale=alt.Scale(zero=False), axis=alt.Axis(tickCount=5)
            ),
            color=alt.Color(
                "série:N",
                title=None,
                scale=alt.Scale(domain=names, range=list(SERIES_COLOURS[_mode()][: len(names)])),
                legend=alt.Legend(orient="top", labelLimit=400, columns=2),
            ),
        )
    )
    nearest = alt.selection_point(nearest=True, on="pointerover", fields=["jour"], empty=False)
    pointer = (
        alt.Chart(_data(list(wide.values())))
        .mark_rule(strokeWidth=1, color="#808b86")
        .encode(
            x=x,
            opacity=alt.condition(nearest, alt.value(0.9), alt.value(0)),
            tooltip=[
                alt.Tooltip("jour:T", title="Date", format="%d/%m/%Y"),
                *(alt.Tooltip(f"{name}:N") for name in names),
            ],
        )
        .add_params(nearest)
    )
    _show(alt.layer(drawn, pointer).properties(height=_HEIGHT), description)


def _span(rows: Sequence[tuple[str, float, str]]) -> list[float]:
    """Laisse la place d'écrire la valeur au bout de chaque barre."""
    low = min(0.0, *(row[1] for row in rows))
    high = max(0.0, *(row[1] for row in rows))
    margin = (high - low or 1) * 0.25
    return [low - margin if low < 0 else 0, high + margin]


def bars(rows: Sequence[tuple[str, float, str]], description: str) -> None:
    """Barres horizontales : nom, longueur, valeur écrite au bout."""
    mode = _mode()
    values = [{"nom": n, "longueur": length, "valeur": text} for n, length, text in rows]
    base = alt.Chart(_data(values)).encode(
        y=alt.Y(
            "nom:N", sort=None, title=None, axis=alt.Axis(ticks=False, domain=False, labelLimit=150)
        ),
        x=alt.X(
            "longueur:Q", title=None, axis=None, scale=alt.Scale(domain=_span(rows), nice=False)
        ),
        tooltip=[alt.Tooltip("nom:N", title="Nom"), alt.Tooltip("valeur:N", title="Valeur")],
    )
    drawn = base.mark_bar(size=_BAR, cornerRadiusEnd=4).encode(
        color=alt.condition(
            "datum.longueur < 0", alt.value(_LOSS[mode]), alt.value(SERIES_COLOURS[mode][0])
        )
    )
    ink = "#e7eeea" if mode == "dark" else "#17211d"
    right = base.transform_filter("datum.longueur >= 0").mark_text(align="left", dx=6, color=ink)
    left = base.transform_filter("datum.longueur < 0").mark_text(align="right", dx=-6, color=ink)
    layers = alt.layer(drawn, right.encode(text="valeur:N"), left.encode(text="valeur:N"))
    _show(layers.properties(height=alt.Step(_STEP)), description)
