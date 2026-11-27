"""Fase 2: lê as abas mensais dos xlsx de ITBI e grava parquet tipado, particionado por ano.

Saída: data/processed/bruto/ano=AAAA/dados.parquet

Aqui só se lê e tipa. Filtros, R$/m² e outliers ficam em clean.py.

Uso:
    uv run python -m itbi.ingest              # todos os xlsx em data/raw/
    uv run python -m itbi.ingest --anos 2025
"""

from __future__ import annotations

import argparse
import re
import sys
import time
import unicodedata
from pathlib import Path

import pandas as pd

from itbi.config import PROCESSED_DIR, RAW_DIR

BRUTO_DIR = PROCESSED_DIR / "bruto"

# Layout idêntico de 2006 a 2025: 28 colunas na mesma ordem. Mapeia por POSIÇÃO e confere o
# nome, porque alguns anos (2019, 2022) trazem a coluna 27 com o nome errado.
# (nome canônico, prefixo esperado no cabeçalho normalizado, tipo)
COLUNAS: list[tuple[str, str, str]] = [
    ("sql", "n do cadastro", "sql"),
    ("logradouro", "nome do logradouro", "texto"),
    ("numero", "numero", "inteiro"),
    ("complemento", "complemento", "texto"),
    ("bairro", "bairro", "texto"),
    ("referencia", "referencia", "texto"),
    ("cep", "cep", "inteiro"),
    ("natureza", "natureza de transacao", "texto"),
    ("valor_transacao", "valor de transacao", "decimal"),
    ("data_transacao", "data de transacao", "data"),
    ("valor_venal_ref", "valor venal de referencia", "decimal"),
    ("proporcao_transmitida_pct", "proporcao transmitida", "decimal"),
    ("valor_venal_ref_proporcional", "valor venal de referencia (proporcional)", "decimal"),
    ("base_calculo", "base de calculo", "decimal"),
    ("tipo_financiamento", "tipo de financiamento", "texto"),
    ("valor_financiado", "valor financiado", "decimal"),
    ("cartorio", "cartorio", "texto"),
    ("matricula", "matricula", "inteiro"),
    ("situacao_sql", "situacao do sql", "texto"),
    ("area_terreno_m2", "area do terreno", "decimal"),
    ("testada_m", "testada", "decimal"),
    ("fracao_ideal", "fracao ideal", "decimal"),
    ("area_construida_m2", "area construida", "decimal"),
    ("uso_codigo", "uso (iptu)", "inteiro"),
    ("uso_descricao", "descricao do uso", "texto"),
    ("padrao_codigo", "padrao (iptu)", "inteiro"),
    # nome errado em 2019/2022 ("ACC (IPTU)") e com erro de digitação em 2026 ("pardão")
    ("padrao_descricao", "descricao do padrao|descricao do pardao|acc (iptu)", "texto"),
    ("acc_ano", "acc (iptu)", "inteiro"),
]
N_COLUNAS = len(COLUNAS)

MESES = {m: i for i, m in enumerate(
    ["JAN", "FEV", "MAR", "ABR", "MAI", "JUN", "JUL", "AGO", "SET", "OUT", "NOV", "DEZ"], 1
)}
ABA_MENSAL = re.compile(r"^\s*([A-Z]{3})-(\d{4})\s*$")


class LayoutInesperado(Exception):
    pass


def _normalizar(texto: object) -> str:
    s = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    s = s.lower().replace("°", "").replace("º", "")
    return re.sub(r"\s+", " ", s).strip()


def validar_cabecalho(cabecalho: list[object], aba: str) -> None:
    if len(cabecalho) < N_COLUNAS:
        raise LayoutInesperado(f"{aba}: {len(cabecalho)} colunas, esperado {N_COLUNAS}")
    erros = []
    for i, (nome, esperado, _) in enumerate(COLUNAS):
        atual = _normalizar(cabecalho[i])
        if not any(atual.startswith(p) for p in esperado.split("|")):
            erros.append(f"col {i + 1} ({nome}): '{cabecalho[i]}'")
    if erros:
        raise LayoutInesperado(f"{aba}: cabeçalho diferente do esperado: " + "; ".join(erros))


def _parece_dados(linha: list[object]) -> bool:
    """A 1ª linha já é uma transação? (SQL numérico + natureza no formato '1.Compra e venda')."""
    if len(linha) < N_COLUNAS:
        return False
    sql = str(linha[0]).strip().replace(".", "").replace("-", "")
    natureza = str(linha[7] or "")
    return sql.isdigit() and re.match(r"^\d+\s*\.\s*\D", natureza) is not None


def _so_digitos(s: pd.Series) -> pd.Series:
    """Converte para string de dígitos ('8601700969.0' -> '8601700969')."""
    num = pd.to_numeric(s, errors="coerce")
    como_num = num.dropna().astype("int64").astype(str)
    resto = s[num.isna() & s.notna()].astype(str).str.replace(r"\D", "", regex=True)
    out = pd.Series(pd.NA, index=s.index, dtype="string")
    out.loc[como_num.index] = como_num
    out.loc[resto.index] = resto.replace("", pd.NA)
    return out


def tipar(df: pd.DataFrame) -> pd.DataFrame:
    """Aplica os tipos de COLUNAS e registra em `problemas` as células que não converteram."""
    out = pd.DataFrame(index=df.index)
    problemas = pd.Series("", index=df.index, dtype="string")
    for nome, _, tipo in COLUNAS:
        s = df[nome]
        vazio = s.isna() | (s.astype(str).str.strip() == "")
        if tipo == "texto":
            conv = s.where(~vazio).astype("string").str.strip()
            ok = pd.Series(True, index=s.index)
        elif tipo == "sql":
            # Menor SQL válido: setor 001, quadra 001, lote 0001 -> 9 dígitos significativos.
            digitos = _so_digitos(s).str.lstrip("0")
            ok = digitos.str.len().between(9, 11).fillna(False).astype(bool)
            conv = digitos.str.zfill(11)
        elif tipo == "inteiro":
            num = pd.to_numeric(s.where(~vazio), errors="coerce")
            ok = num.isna() | (num == num.round())
            conv = num.where(ok).astype("Int64")
        elif tipo == "decimal":
            num = pd.to_numeric(s.where(~vazio), errors="coerce")
            conv, ok = num.astype("Float64"), pd.Series(True, index=s.index)
        elif tipo == "data":
            conv = pd.to_datetime(s.where(~vazio), errors="coerce", dayfirst=True)
            ok = pd.Series(True, index=s.index)
        else:  # pragma: no cover
            raise ValueError(tipo)
        falhou = ~vazio & (conv.isna() | ~ok)
        problemas = problemas.mask(falhou, problemas + nome + ";")
        out[nome] = conv.where(~falhou) if tipo != "texto" else conv
    # Linhas deslocadas uma coluna para a esquerda (ex.: CEP caindo em "natureza"):
    # a natureza válida sempre começa com o código, ex. "1.Compra e venda".
    desalinhada = ~out["natureza"].fillna("").str.match(r"^\d+\s*\.\s*\D")
    problemas = problemas.mask(desalinhada, "desalinhada;" + problemas)
    out["problemas"] = problemas.str.rstrip(";").replace("", pd.NA)
    return out


def ler_arquivo(caminho: Path) -> pd.DataFrame:
    xls = pd.ExcelFile(caminho, engine="calamine")
    partes, sem_cabecalho, com_cabecalho = [], [], 0
    for aba in xls.sheet_names:
        m = ABA_MENSAL.match(aba)
        if not m or m.group(1) not in MESES:
            continue  # LEGENDA, EXPLICAÇÕES, tabelas de referência
        bruto = pd.read_excel(xls, sheet_name=aba, header=None, dtype=object)
        if bruto.empty:
            continue
        primeira = bruto.iloc[0].tolist()
        if _parece_dados(primeira):
            # Algumas abas vêm sem cabeçalho (ex.: JAN e OUT de 2024): o layout é o mesmo
            # das demais abas do arquivo, conferido abaixo.
            sem_cabecalho.append(aba)
            dados = bruto.iloc[:, :N_COLUNAS].copy()
        else:
            validar_cabecalho(primeira, aba)
            com_cabecalho += 1
            dados = bruto.iloc[1:, :N_COLUNAS].copy()
        dados.columns = [c[0] for c in COLUNAS]
        dados = dados.dropna(how="all")
        dados["linha_planilha"] = dados.index + 1  # índice 0 = linha 1 do Excel
        dados["aba"] = aba
        dados["ano_ref"] = int(m.group(2))
        dados["mes_ref"] = MESES[m.group(1)]
        partes.append(dados)
    if not partes:
        raise LayoutInesperado(f"{caminho.name}: nenhuma aba mensal encontrada")
    if sem_cabecalho and not com_cabecalho:
        raise LayoutInesperado(
            f"{caminho.name}: nenhuma aba com cabeçalho para confirmar o layout de {sem_cabecalho}"
        )
    df = pd.concat(partes, ignore_index=True)
    meta = df[["ano_ref", "mes_ref", "aba", "linha_planilha"]]
    out = pd.concat([meta.reset_index(drop=True), tipar(df).reset_index(drop=True)], axis=1)
    out["ano_ref"] = out["ano_ref"].astype("int16")
    out["mes_ref"] = out["mes_ref"].astype("int8")
    out["linha_planilha"] = out["linha_planilha"].astype("int32")
    out["aba"] = out["aba"].astype("string")
    return out


def anos_disponiveis() -> list[int]:
    anos = []
    for p in RAW_DIR.glob("itbi_*.xlsx"):
        m = re.fullmatch(r"itbi_(\d{4})\.xlsx", p.name)
        if m:
            anos.append(int(m.group(1)))
    return sorted(anos)


def ingerir_ano(ano: int) -> pd.DataFrame:
    df = ler_arquivo(RAW_DIR / f"itbi_{ano}.xlsx")
    destino = BRUTO_DIR / f"ano={ano}"
    destino.mkdir(parents=True, exist_ok=True)
    df.drop(columns="ano_ref").to_parquet(destino / "dados.parquet", index=False)
    return df


def main(argv: list[str] | None = None) -> int:
    from itbi.download import parse_anos

    ap = argparse.ArgumentParser(description="Converte os xlsx de ITBI em parquet.")
    ap.add_argument("--anos", default="todos", help="'2025', '2019-2026', 'todos' (padrão)")
    args = ap.parse_args(argv)

    disponiveis = anos_disponiveis()
    anos = [a for a in parse_anos(args.anos, disponiveis) if a in disponiveis]
    if not anos:
        print("Nenhum xlsx encontrado. Rode antes: uv run python -m itbi.download --anos 2025")
        return 1

    erro = False
    for ano in anos:
        t0 = time.perf_counter()
        try:
            df = ingerir_ano(ano)
        except LayoutInesperado as e:
            print(f"{ano}: ERRO de layout: {e}", file=sys.stderr)
            erro = True
            continue
        n_prob = int(df["problemas"].notna().sum())
        print(
            f"{ano}: {len(df):>8,} linhas, {df['mes_ref'].nunique()} meses, "
            f"{n_prob:,} com problema de tipo ({time.perf_counter() - t0:.1f}s)"
        )
        if n_prob:
            cont = df["problemas"].dropna().str.split(";").explode().value_counts()
            print("       " + ", ".join(f"{k}={v}" for k, v in cont.head(6).items()))
    return 1 if erro else 0


if __name__ == "__main__":
    sys.exit(main())
