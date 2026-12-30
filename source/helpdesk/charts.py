"""Chart data and Vega-Lite descriptions for one bill. No drawing and no model calls here."""

from datetime import date

from .models import Extraction

# Each group keeps its colour on every bill. Order and colours were checked for colour blindness.
GROUP_COLORS = {
    "Energy": "#6C4CF1",
    "GST and taxes": "#EB6834",
    "Fuel price adjustment": "#1BAF7A",
    "Fixed charges": "#C04BD8",
    "Surcharges": "#EDA100",
    "Other": "#2A78D6",
}
_CHARGE_GROUPS = {"energy": "Energy", "fpa": "Fuel price adjustment", "fixed": "Fixed charges", "surcharge": "Surcharges"}
_TAXES = "GST and taxes"
AMOUNT = "Bill amount"
UNITS = "Units"
# The ring fills the space it has, leaving room for the percentages around it.
_RADIUS = "(min(width, height) / 2 - 24)"


def breakdown(e: Extraction) -> tuple[list[dict], float]:
    """Charges and taxes together as pie slices, and the total of the credits a pie can't show."""
    b = e.bill
    amounts: dict[str, float] = {}
    credits = 0.0
    lines = [(_CHARGE_GROUPS.get(x.type, "Other"), x.amount) for x in b.charges]
    lines += [(_TAXES, x.amount) for x in b.taxes]
    # Some bills print only a combined tax figure.
    if not b.taxes and b.total_taxes:
        lines.append((_TAXES, b.total_taxes))
    for group, amount in lines:
        if amount is None:
            continue
        if amount < 0:
            credits += amount
            continue
        amounts[group] = amounts.get(group, 0) + amount
    total = sum(amounts.values())
    slices = [
        {"part": group, "amount": round(amounts[group], 2), "share": amounts[group] / total, "order": order}
        for order, group in enumerate(GROUP_COLORS)
        if amounts.get(group)
    ]
    return slices, round(credits, 2)


def history(e: Extraction, measure: str) -> list[dict]:
    """Past months and this one, oldest first, leaving out months with no printed value."""
    attribute, current = ("bill_amount", e.bill.current_bill) if measure == AMOUNT else ("units", e.bill.units_consumed)
    values = {h.month: getattr(h, attribute) for h in e.facts.history}
    if e.bill.bill_month and current is not None:
        values[e.bill.bill_month] = current
    points = []
    for month, value in sorted(values.items()):
        if value is None:
            continue
        year, number = map(int, month.split("-"))
        points.append({
            "month": date(year, number, 1).strftime("%b %y"),
            "value": value,
            "when": "This month" if month == e.bill.bill_month else "Past month",
        })
    return points


def pie_spec(slices: list[dict]) -> dict:
    """A donut: hover or select a legend entry to pick out one part."""
    return {
        "height": 460,
        "data": {"values": slices},
        "encoding": {
            "theta": {"field": "amount", "type": "quantitative", "stack": True},
            "order": {"field": "order"},
            "opacity": {"condition": {"param": "pick", "value": 1}, "value": 0.35},
            "tooltip": [
                {"field": "part", "title": "Part"},
                {"field": "amount", "title": "PKR", "format": ",.2f"},
                {"field": "share", "title": "Share", "format": ".1%"},
            ],
        },
        "layer": [
            {
                "params": [
                    {"name": "pick", "select": {"type": "point", "fields": ["part"], "on": "pointerover"},
                     "bind": "legend"},
                ],
                "mark": {"type": "arc", "innerRadius": {"expr": f"{_RADIUS} * 0.55"},
                         "outerRadius": {"expr": _RADIUS}, "stroke": "#FBFAFF",
                         "strokeWidth": 2, "cursor": "pointer"},
                "encoding": {"color": {
                    "field": "part", "type": "nominal",
                    "scale": {"domain": [s["part"] for s in slices],
                              "range": [GROUP_COLORS[s["part"]] for s in slices]},
                    "legend": {"orient": "bottom", "columns": 2, "title": None},
                }},
            },
            {
                # Small slices stay unlabelled; the tooltip and the table beside the chart have them.
                "transform": [{"filter": "datum.share >= 0.06"}],
                "mark": {"type": "text", "radius": {"expr": f"{_RADIUS} + 16"}, "fontSize": 13, "fill": "#1F1B2E"},
                "encoding": {"text": {"field": "share", "format": ".0%"}},
            },
        ],
    }


def line_spec(points: list[dict], measure: str) -> dict:
    """Month by month. The nearest point lights up as the pointer moves."""
    title = "PKR" if measure == AMOUNT else "Units (kWh)"
    return {
        "height": 250,
        "data": {"values": points},
        "encoding": {
            "x": {"field": "month", "type": "ordinal", "sort": None, "title": None, "axis": {"labelAngle": -45}},
            "y": {"field": "value", "type": "quantitative", "title": title, "axis": {"format": "~s"}},
            "tooltip": [
                {"field": "month", "title": "Month"},
                {"field": "value", "title": title, "format": ",.2~f"},
                {"field": "when", "title": "Period"},
            ],
        },
        "layer": [
            {"mark": {"type": "line", "color": "#6C4CF1", "strokeWidth": 2}},
            {
                "params": [{"name": "near", "select": {"type": "point", "on": "pointerover", "nearest": True,
                                                        "clear": "pointerout"}}],
                "mark": {"type": "point", "filled": True, "opacity": 1, "stroke": "#FBFAFF", "strokeWidth": 2},
                "encoding": {
                    "size": {"condition": {"param": "near", "empty": False, "value": 260}, "value": 100},
                    "color": {"condition": {"test": "datum.when === 'This month'", "value": "#EB6834"},
                              "value": "#6C4CF1"},
                },
            },
        ],
    }
