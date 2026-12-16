"""Editable reference values. Sources and modeling assumptions are in docs/process.md."""

# Molar mass [g/mol], density [g/cm³] and an assumed dissolution valence.
MATERIALS = {
    "Iron · Fe(II)": dict(mass=55.845, density=7.87, charge=2),
    "Iron · Fe(III)": dict(mass=55.845, density=7.87, charge=3),
    "Aluminum · Al(III)": dict(mass=26.982, density=2.70, charge=3),
    "Copper · Cu(II)": dict(mass=63.546, density=8.96, charge=2),
    "Nickel · Ni(II)": dict(mass=58.693, density=8.90, charge=2),
    "Titanium · Ti(IV)": dict(mass=47.867, density=4.506, charge=4),
}

# Conductivity [S/m] at 20 °C. Salt identity only selects a conductivity.
ELECTROLYTES = {
    "NaCl · 5 wt%": dict(conductivity=7.01),
    "NaCl · 10 wt%": dict(conductivity=12.6),
    "NaCl · 15 wt%": dict(conductivity=17.1),
    "NaNO₃ · 5 wt%": dict(conductivity=4.62),
    "NaNO₃ · 10 wt%": dict(conductivity=8.26),
    "NaNO₃ · 15 wt%": dict(conductivity=11.1),
}
