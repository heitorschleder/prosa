"""Money shown to people. Amounts stay integer centavos everywhere else."""


def format_brl(minor: int) -> str:
    """`123456` → `R$ 1.234,56`."""
    sign = "-" if minor < 0 else ""
    reais, centavos = divmod(abs(minor), 100)
    return f"{sign}R$ {reais:,}".replace(",", ".") + f",{centavos:02d}"
