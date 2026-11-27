"""Dash dashboard: answers the project's question from the warehouse.

Run the pipeline first (python run_pipeline.py), then: python dashboard/app.py
and open http://127.0.0.1:8050 in a browser.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # lets "python dashboard/app.py" import the src package

import duckdb  # noqa: E402
import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
from dash import Dash, Input, Output, dcc, html  # noqa: E402

from src.config import DUCKDB_PATH  # noqa: E402
from src.transform.rules import price_gap  # noqa: E402

QUERY = """
    SELECT c.country_name, c.country_code, m.month, m.year,
           f.avg_price_eur_mwh, f.negative_price_hours, f.wind_solar_share,
           f.renewable_band, f.is_complete_month
    FROM fact_country_month AS f
    JOIN dim_country AS c USING (country_key)
    JOIN dim_month AS m USING (month_key)
    ORDER BY c.country_name, m.month
"""

# One blue hue from light to dark for the ordered bands (validated with the dataviz palette checks).
BAND_COLORS = {"low": "#86b6ef", "mid": "#2a78d6", "high": "#104281"}
BAR_COLOR = "#2a78d6"
INK, MUTED, GRID, SURFACE = "#0b0b0b", "#52514e", "#e7e6e2", "#fcfcfb"


def load_data(db_path=DUCKDB_PATH):
    """The fact table joined with its two dimensions, or None when the warehouse does not exist yet."""
    if not Path(db_path).exists():
        return None
    with duckdb.connect(str(db_path), read_only=True) as con:
        return con.execute(QUERY).df()


def style(fig, height):
    """Quiet chart chrome: light grid, no plot border, legend above the plot."""
    fig.update_layout(
        template="plotly_white", height=height, margin=dict(l=10, r=10, t=40, b=10),
        font=dict(family="Inter, system-ui, sans-serif", size=13, color=INK),
        paper_bgcolor=SURFACE, plot_bgcolor=SURFACE,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0, title_text=""),
        hoverlabel=dict(bgcolor="white", font_size=13),
    )
    fig.update_xaxes(gridcolor=GRID, zerolinecolor=GRID, linecolor=GRID)
    fig.update_yaxes(gridcolor=GRID, zerolinecolor=MUTED, linecolor=GRID)
    return fig


def empty_figure(message, height):
    fig = go.Figure()
    fig.add_annotation(text=message, showarrow=False, font=dict(size=15, color=MUTED))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    return style(fig, height)


def scatter_chart(months):
    """Chart 1: each dot is one month of one country; one small panel per country."""
    data = months.assign(share_pct=months["wind_solar_share"] * 100)
    fig = px.scatter(
        data, x="share_pct", y="avg_price_eur_mwh", color="renewable_band",
        facet_col="country_name", facet_col_wrap=4, facet_row_spacing=0.12,
        category_orders={"renewable_band": ["low", "mid", "high"]},
        color_discrete_map=BAND_COLORS, custom_data=["month", "negative_price_hours"],
        labels={"share_pct": "Wind + solar share (%)", "avg_price_eur_mwh": "Price (€/MWh)",
                "renewable_band": "Renewable month"},
    )
    fig.update_traces(
        marker=dict(size=9, line=dict(width=1, color=SURFACE)),
        hovertemplate="%{customdata[0]}<br>Wind + solar %{x:.1f}%<br>Price %{y:.0f} €/MWh"
                      "<br>Negative hours %{customdata[1]}<extra></extra>")
    fig.for_each_annotation(lambda a: a.update(text=f"<b>{a.text.split('=')[-1]}</b>"))
    fig.update_xaxes(showticklabels=True)  # every panel gets its own share axis labels
    rows = (data["country_name"].nunique() + 3) // 4
    return style(fig, 300 * rows + 60).update_layout(legend_title_text="Renewable month:")


def gap_chart(gaps):
    """Chart 2: price gap per country (high-renewable months minus low-renewable months)."""
    gaps = gaps.dropna(subset=["price_gap"]).sort_values("price_gap", ascending=False)
    fig = go.Figure(go.Bar(
        x=gaps["price_gap"], y=gaps["country_name"], orientation="h", marker_color=BAR_COLOR,
        text=[f"{gap:+.0f} €/MWh" for gap in gaps["price_gap"]], textposition="outside",
        cliponaxis=False,
        hovertemplate="%{y}: %{x:+.1f} €/MWh in high- vs low-renewable months<extra></extra>"))
    lowest, highest = min(gaps["price_gap"].min(), 0), max(gaps["price_gap"].max(), 0)
    fig.update_layout(barcornerradius=4, bargap=0.35,
                      xaxis_title="€/MWh (below zero: cheaper when wind and solar are high)")
    fig.update_xaxes(range=[lowest * 1.45 - 1, highest * 1.45 + 1])  # room for the value labels
    return style(fig, 90 + 45 * max(len(gaps), 1))


def negative_hours_chart(gaps):
    """Chart 3: negative-price hours per month in each country's low- and high-renewable months."""
    fig = go.Figure()
    for band, column in [("low", "low_neg_hours"), ("high", "high_neg_hours")]:
        fig.add_bar(name=f"{band}-renewable months", x=gaps["country_name"], y=gaps[column],
                    marker_color=BAND_COLORS[band],
                    hovertemplate="%{x}: %{y:.0f} negative-price hours per month<extra></extra>")
    fig.update_layout(barmode="group", barcornerradius=4, bargap=0.3, bargroupgap=0.08,
                      yaxis_title="Negative-price hours per month")
    return style(fig, 380)


def number(value, spec):
    """A table cell: the formatted value, or a dash when there is no value (e.g. no high month)."""
    return "–" if pd.isna(value) else format(value, spec)


def results_table(gaps):
    """The same numbers as a table, so no value is readable only by hovering or by color."""
    header = ["Country", "High months: price", "Low months: price", "Gap",
              "High months: negative h", "Low months: negative h"]
    rows = [html.Tr([html.Td(g.country_name), html.Td(number(g.high_avg_price, ".1f")),
                     html.Td(number(g.low_avg_price, ".1f")), html.Td(number(g.price_gap, "+.1f")),
                     html.Td(number(g.high_neg_hours, ".0f")), html.Td(number(g.low_neg_hours, ".0f"))])
            for g in gaps.itertuples()]
    return html.Table([html.Thead(html.Tr([html.Th(h) for h in header])), html.Tbody(rows)],
                      className="results")


def headline_text(gaps):
    """The answer in one sentence for the current selection."""
    gaps = gaps.dropna(subset=["price_gap"])
    if gaps.empty:
        return "No high- and low-renewable months to compare in this selection."
    cheaper = int((gaps["price_gap"] < 0).sum())
    best = gaps.loc[gaps["price_gap"].idxmin()]
    return (f"High-renewable months were cheaper than low-renewable months in {cheaper} of "
            f"{len(gaps)} countries, by {-gaps['price_gap'].mean():.0f} €/MWh on average. "
            f"{best['country_name']} benefited the most ({best['price_gap']:+.0f} €/MWh), with "
            f"{best['high_neg_hours']:.0f} negative-price hours per month in its high-renewable "
            f"months against {best['low_neg_hours']:.0f} in its low-renewable months.")


def make_figures(df, countries, years):
    """Everything the callback updates, for the selected countries and the year range."""
    months = df[df["country_name"].isin(countries) & df["year"].between(years[0], years[1])
                & df["is_complete_month"] & df["wind_solar_share"].notna()]
    if not countries or months.empty:
        message = "Select at least one country." if not countries else "No complete month in this selection."
        return (message, empty_figure(message, 300), empty_figure(message, 200),
                empty_figure(message, 300), results_table(price_gap(months)))
    gaps = price_gap(months)
    return (headline_text(gaps), scatter_chart(months), gap_chart(gaps),
            negative_hours_chart(gaps), results_table(gaps))


def create_app(db_path=DUCKDB_PATH):
    app = Dash(__name__, title="Renewables and power prices")
    df = load_data(db_path)
    if df is None:
        app.layout = html.Main([html.H1("No warehouse yet"),
                                html.P("Run python run_pipeline.py first, then restart the dashboard.")])
        return app

    countries = sorted(df["country_name"].unique())
    first_year, last_year = int(df["year"].min()), int(df["year"].max())
    app.layout = html.Main([
        html.H1("Do wind and solar lower electricity prices in Europe?"),
        html.P("Monthly day-ahead prices and wind + solar share of net generation in seven countries, "
               f"{df['month'].min()} to {df['month'].max()}. A month is high-, mid- or low-renewable "
               "by where its share ranks among that country's months (thirds). Move the years to "
               "2023-2026 to leave out the 2022 gas-price crisis.", className="lead"),
        html.Div([
            html.Div([html.Label("Countries"),
                      dcc.Checklist(id="countries", options=countries, value=countries, inline=True)]),
            html.Div([html.Label("Years"),
                      dcc.RangeSlider(id="years", min=first_year, max=last_year, step=1,
                                      value=[first_year, last_year],
                                      marks={y: str(y) for y in range(first_year, last_year + 1)})],
                     className="years"),
        ], className="filters"),
        html.P(id="headline", className="headline"),
        html.H2("Price against the wind and solar share, one panel per country"),
        dcc.Graph(id="scatter", config={"displaylogo": False}),
        html.Div([
            html.Div([html.H2("Price gap: high- minus low-renewable months"),
                      dcc.Graph(id="gap", config={"displaylogo": False})]),
            html.Div([html.H2("Negative-price hours per month"),
                      dcc.Graph(id="negative", config={"displaylogo": False})]),
        ], className="pair"),
        html.H2("The numbers (mean of monthly values, €/MWh and hours)"),
        html.Div(id="table"),
        html.P("This is an association, not proof of cause: gas prices also drive electricity prices, "
               "and they fell from their 2022 peak while wind and solar grew. Sources: Energy-Charts "
               "(Fraunhofer ISE; data Bundesnetzagentur | SMARD.de, CC BY 4.0) and Eurostat (nrg_cb_pem).",
               className="note"),
    ])

    @app.callback(
        Output("headline", "children"), Output("scatter", "figure"), Output("gap", "figure"),
        Output("negative", "figure"), Output("table", "children"),
        Input("countries", "value"), Input("years", "value"),
    )
    def update(selected_countries, years):
        return make_figures(load_data(db_path), selected_countries, years)

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=8050, debug=False)
