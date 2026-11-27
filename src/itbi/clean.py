"""Fase 3: limpeza e enriquecimento das transações.

Entrada: data/processed/bruto/ano=AAAA/dados.parquet   (gerado por itbi.ingest)
Saída:   data/processed/transacoes/ano=AAAA/dados.parquet

Nada é filtrado por regra de negócio aqui (natureza, planta, outliers): tudo vira coluna/flag,
e quem consulta decide (ver itbi.db). Só são descartadas linhas estruturalmente quebradas.

Uso:
    uv run python -m itbi.clean
    uv run python -m itbi.clean --anos 2025
"""

from __future__ import annotations

import argparse
import re
import sys
import time

import numpy as np
import pandas as pd

from itbi.config import PROCESSED_DIR
from itbi.ingest import BRUTO_DIR

TRANSACOES_DIR = PROCESSED_DIR / "transacoes"

# Complemento que indica unidade autônoma (apto, sala, vaga, torre...).
RE_UNIDADE = re.compile(
    r"(?:^|[^A-Z])(?:AP|APT|APTO|APART|APARTAMENTO|UNID|UNIDADE|UN|STUDIO|SALA|SL|CJ|CONJ|CONJUNTO|"
    r"LOJA|LJ|VG|VAGA|BOX|TORRE|TR|BL|BLOCO|CASA)(?:[^A-Z]|$)"
)
RE_VAGA = re.compile(r"(?:^|[^A-Z])(?:VG|VAGA|VAGAS|BOX|GARAGEM)(?:[^A-Z]|$)")
RE_SALA = re.compile(r"(?:^|[^A-Z])(?:SALA|SL|CJ|CONJ|CONJUNTO)(?:[^A-Z]|$)")
RE_LOJA = re.compile(r"(?:^|[^A-Z])(?:LOJA|LJ)(?:[^A-Z]|$)")

# Código de uso do IPTU -> tipo de imóvel (ver aba "Tabela de USOS").
TIPO_POR_USO = {
    0: "Terreno",
    10: "Casa", 12: "Casa", 13: "Casa", 14: "Casa",
    20: "Apartamento", 21: "Prédio", 22: "Prédio",
    23: "Vaga de garagem", 24: "Vaga de garagem", 63: "Vaga de garagem",
    25: "Flat", 85: "Flat",
    26: "Depósito",
    30: "Sala comercial", 31: "Prédio", 32: "Prédio",
    40: "Loja", 41: "Loja", 42: "Loja", 43: "Comercial (outros)",
    50: "Galpão/Indústria", 51: "Galpão/Indústria", 60: "Galpão/Indústria",
    61: "Comercial (outros)", 62: "Comercial (outros)", 64: "Comercial (outros)",
}
TIPO_OUTROS = "Outros"

# Limites por ano para marcar R$/m² fora da curva (percentis).
PCT_OUTLIER = (0.005, 0.995)
VALOR_MINIMO = 1_000.0  # abaixo disso é quase sempre erro de digitação


def _tipo_planta(complemento: pd.Series) -> pd.Series:
    """Na venda na planta o uso do IPTU é do imóvel antigo do lote: infere pelo complemento."""
    c = complemento.fillna("").str.upper()
    tipo = pd.Series("Apartamento", index=c.index, dtype="string")
    tipo = tipo.mask(c.str.contains(RE_SALA), "Sala comercial")
    tipo = tipo.mask(c.str.contains(RE_LOJA), "Loja")
    tipo = tipo.mask(c.str.contains(RE_VAGA), "Vaga de garagem")
    return tipo


def limpar(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    descartes: dict[str, int] = {}

    def descartar(mascara: pd.Series, motivo: str) -> None:
        nonlocal df
        n = int(mascara.sum())
        if n:
            descartes[motivo] = n
            df = df[~mascara]

    prob = df["problemas"].fillna("")
    descartar(prob.str.contains("desalinhada"), "linha desalinhada")
    descartar(df["sql"].isna(), "SQL inválido")
    descartar(df["valor_transacao"].isna() | (df["valor_transacao"] <= 0), "valor ausente/zero")
    df = df.copy()

    # --- natureza ---
    nat = df["natureza"].str.extract(r"^\s*(\d+)\s*\.\s*(.*)$")
    df["natureza_codigo"] = pd.to_numeric(nat[0]).astype("Int16")
    df["natureza_descricao"] = nat[1].str.strip().astype("string")
    df["compra_venda"] = df["natureza_codigo"].eq(1).fillna(False).astype(bool)

    # --- SQL: setor(3) quadra(3) lote(4) dígito(1) ---
    s = df["sql"]
    df["setor"] = s.str[0:3]
    df["quadra"] = s.str[3:6]
    df["lote"] = s.str[6:10]
    df["sql_formatado"] = s.str[0:3] + "." + s.str[3:6] + "." + s.str[6:10] + "-" + s.str[10]
    df["cep"] = df["cep"].astype("string").str.zfill(8)

    # --- venda na planta (unidade vendida no SQL do terreno do empreendimento) ---
    comp = df["complemento"].fillna("").str.upper()
    unidade = comp.str.contains(RE_UNIDADE)
    prop = df["proporcao_transmitida_pct"]
    lote_inteiro = df["fracao_ideal"].fillna(1) >= 0.999
    area = df["area_construida_m2"].fillna(0)
    df["na_planta"] = (
        (prop < 1) | (unidade & lote_inteiro & ((area == 0) | (prop < 100)))
    ).fillna(False).astype(bool)

    # --- tipo de imóvel ---
    tipo = df["uso_codigo"].map(TIPO_POR_USO).fillna(TIPO_OUTROS).astype("string")
    df["tipo_imovel"] = tipo.mask(df["na_planta"], _tipo_planta(df["complemento"]))

    # --- transmissão parcial (ex.: 50% de um imóvel): normaliza para o imóvel inteiro ---
    planta = df["na_planta"]
    df["parcial"] = (~planta & (prop >= 1) & (prop < 100)).fillna(False).astype(bool)
    fator = np.where(df["parcial"], prop / 100.0, 1.0)
    df["valor_imovel_inteiro"] = (df["valor_transacao"] / fator).astype("Float64")

    # --- R$/m² (só quando a área do IPTU corresponde ao imóvel vendido) ---
    construido = ~planta & (area > 0) & df["tipo_imovel"].ne("Terreno")
    df["preco_m2"] = (df["valor_imovel_inteiro"] / df["area_construida_m2"]).where(construido)
    terreno = ~planta & df["tipo_imovel"].eq("Terreno") & (df["area_terreno_m2"] > 0)
    df["preco_m2_terreno"] = (df["valor_imovel_inteiro"] / df["area_terreno_m2"]).where(terreno)

    # --- comparação com o valor venal (sem sentido na planta: VVR é do lote todo) ---
    df["abaixo_venal"] = (
        ~planta & (df["valor_transacao"] < df["valor_venal_ref_proporcional"])
    ).fillna(False).astype(bool)

    # --- outliers: marcados, não removidos ---
    out = df["valor_transacao"] < VALOR_MINIMO
    for col in ("preco_m2", "preco_m2_terreno"):
        v = df[col].dropna()
        if len(v) > 100:
            lo, hi = v.quantile(PCT_OUTLIER)
            out |= (df[col] < lo) | (df[col] > hi)
    df["outlier"] = out.fillna(False).astype(bool)

    df = df.drop(columns=["natureza", "problemas"])
    return df.reset_index(drop=True), descartes


def anos_disponiveis() -> list[int]:
    return sorted(
        int(p.name.split("=")[1]) for p in BRUTO_DIR.glob("ano=*") if (p / "dados.parquet").exists()
    )


def limpar_ano(ano: int) -> tuple[pd.DataFrame, dict[str, int]]:
    bruto = pd.read_parquet(BRUTO_DIR / f"ano={ano}" / "dados.parquet")
    df, descartes = limpar(bruto)
    destino = TRANSACOES_DIR / f"ano={ano}"
    destino.mkdir(parents=True, exist_ok=True)
    df.to_parquet(destino / "dados.parquet", index=False)
    return df, descartes


def main(argv: list[str] | None = None) -> int:
    from itbi.download import parse_anos

    ap = argparse.ArgumentParser(description="Limpa e enriquece as transações de ITBI.")
    ap.add_argument("--anos", default="todos")
    args = ap.parse_args(argv)

    disp = anos_disponiveis()
    anos = [a for a in parse_anos(args.anos, disp) if a in disp]
    if not anos:
        print("Nada para limpar. Rode antes: uv run python -m itbi.ingest")
        return 1
    for ano in anos:
        t0 = time.perf_counter()
        df, descartes = limpar_ano(ano)
        cv = df[df["compra_venda"]]
        print(
            f"{ano}: {len(df):>8,} linhas | compra e venda {len(cv):,} "
            f"(na planta {int(cv['na_planta'].sum()):,}, com R$/m² {int(cv['preco_m2'].notna().sum()):,}, "
            f"outlier {int(cv['outlier'].sum()):,}) ({time.perf_counter() - t0:.1f}s)"
        )
        if descartes:
            print("       descartadas: " + ", ".join(f"{k}={v}" for k, v in descartes.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
