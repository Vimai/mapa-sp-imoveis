import datetime as dt

import openpyxl
import pandas as pd
import pytest

from itbi.ingest import COLUNAS, LayoutInesperado, ler_arquivo, validar_cabecalho

CABECALHO = [
    "N° do Cadastro (SQL)", "Nome do Logradouro", "Número", "Complemento", "Bairro",
    "Referência", "CEP", "Natureza de Transação",
    "Valor de Transação (declarado pelo contribuinte)", "Data de Transação",
    "Valor Venal de Referência", "Proporção Transmitida (%)",
    "Valor Venal de Referência (proporcional)", "Base de Cálculo adotada",
    "Tipo de Financiamento", "Valor Financiado", "Cartório de Registro",
    "Matrícula do Imóvel", "Situação do SQL", "Área do Terreno (m2)", "Testada (m)",
    "Fração Ideal", "Área Construída (m2)", "Uso (IPTU)", "Descrição do uso (IPTU)",
    "Padrão (IPTU)", "Descrição do padrão (IPTU)", "ACC (IPTU)",
]

LINHA_OK = [
    404805434, "R ALEXANDRE LEVI", 100, "AP 04 E VG", None, "ED PQ CANTAREIRA", 1520000,
    "1.Compra e venda", 82131.35, dt.datetime(2005, 10, 7), 82132.35, 100, 82132.35, 82131.35,
    None, 53000, "6º Cartório", 155480, "Ativo Predial", 7774, 95.69, 0.0032, 93, 20,
    "APARTAMENTO", 22, "RESIDENCIAL VERTICAL", 2002,
]


def _xlsx(tmp_path, abas: dict[str, list[list]]):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for nome, linhas in abas.items():
        ws = wb.create_sheet(nome)
        for linha in linhas:
            ws.append(linha)
    p = tmp_path / "itbi_2006.xlsx"
    wb.save(p)
    return p


def test_cabecalho_tem_28_colunas():
    assert len(COLUNAS) == len(CABECALHO) == 28
    validar_cabecalho(CABECALHO, "JAN-2006")


def test_cabecalho_aceita_nome_errado_da_coluna_27():
    cab = CABECALHO.copy()
    cab[26] = "ACC (IPTU)"  # como em 2019 e 2022
    validar_cabecalho(cab, "JAN-2019")


def test_cabecalho_rejeita_coluna_trocada():
    cab = CABECALHO.copy()
    cab[8], cab[9] = cab[9], cab[8]
    with pytest.raises(LayoutInesperado):
        validar_cabecalho(cab, "JAN-2006")


def test_ler_arquivo(tmp_path):
    ruim = LINHA_OK.copy()
    ruim[18] = dt.datetime(2025, 4, 23)  # data na coluna de texto: aceita como texto
    ruim[9] = "não é data"
    ruim[0] = "12-345"  # SQL inválido (poucos dígitos depois de limpar)
    p = _xlsx(tmp_path, {
        "JAN-2006": [CABECALHO, LINHA_OK, [None] * 28, ruim],
        "FEV-2006": [CABECALHO, LINHA_OK],
        "LEGENDA": [["qualquer coisa"]],
    })
    df = ler_arquivo(p)

    assert len(df) == 3  # linha vazia descartada, LEGENDA ignorada
    assert sorted(df["mes_ref"].unique()) == [1, 2]
    ok = df.iloc[0]
    assert ok["sql"] == "00404805434"  # zero à esquerda restaurado
    assert ok["cep"] == 1520000
    assert ok["data_transacao"] == pd.Timestamp(2005, 10, 7)
    assert ok["valor_transacao"] == pytest.approx(82131.35)
    assert pd.isna(ok["problemas"])
    assert ok["linha_planilha"] == 2

    r = df[df["linha_planilha"] == 4].iloc[0]
    assert set(r["problemas"].split(";")) == {"sql", "data_transacao"}
    assert pd.isna(r["sql"]) and pd.isna(r["data_transacao"])


def test_aba_sem_cabecalho(tmp_path):
    p = _xlsx(tmp_path, {
        "JAN-2006": [LINHA_OK, LINHA_OK],  # sem cabeçalho (como JAN-2024)
        "FEV-2006": [CABECALHO, LINHA_OK],
    })
    df = ler_arquivo(p)
    assert len(df) == 3
    jan = df[df["mes_ref"] == 1]
    assert jan["linha_planilha"].tolist() == [1, 2]
    assert jan["problemas"].isna().all()


def test_aba_sem_cabecalho_sem_outra_para_confirmar(tmp_path):
    p = _xlsx(tmp_path, {"JAN-2006": [LINHA_OK]})
    with pytest.raises(LayoutInesperado):
        ler_arquivo(p)


def test_cabecalho_com_erro_de_digitacao_2026():
    cab = CABECALHO.copy()
    cab[26] = "Descrição do pardão (IPTU)"
    validar_cabecalho(cab, "FEV-2026")


def test_linha_desalinhada(tmp_path):
    deslocada = LINHA_OK[:5] + LINHA_OK[6:] + [None]  # some "referencia": CEP vai para natureza
    p = _xlsx(tmp_path, {"JAN-2006": [CABECALHO, LINHA_OK, deslocada]})
    df = ler_arquivo(p)
    assert pd.isna(df.iloc[0]["problemas"])
    assert df.iloc[1]["problemas"].startswith("desalinhada")
