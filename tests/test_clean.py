import pandas as pd
import pytest

from itbi.clean import limpar
from itbi.db import Filtros


def _linha(**kw):
    base = dict(  # noqa: C408
        mes_ref=1, aba="JAN-2025", linha_planilha=2, sql="00404805434",
        logradouro="R X", numero=100, complemento=None, bairro="B", referencia=None,
        cep=1520000, natureza="1.Compra e venda", valor_transacao=500_000.0,
        data_transacao=pd.Timestamp(2024, 12, 1), valor_venal_ref=400_000.0,
        proporcao_transmitida_pct=100.0, valor_venal_ref_proporcional=400_000.0,
        base_calculo=500_000.0, tipo_financiamento=None, valor_financiado=0.0,
        cartorio=None, matricula=1, situacao_sql="Ativo Predial", area_terreno_m2=1000.0,
        testada_m=10.0, fracao_ideal=0.01, area_construida_m2=100.0, uso_codigo=20,
        uso_descricao="APARTAMENTO", padrao_codigo=22, padrao_descricao="RV", acc_ano=2000,
        problemas=None,
    )
    base.update(kw)
    return base


def _df(*linhas):
    df = pd.DataFrame(list(linhas))
    for c in ("sql", "complemento", "natureza", "problemas"):
        df[c] = df[c].astype("string")
    return df


def test_apartamento_normal():
    df, desc = limpar(_df(_linha(complemento="AP 51")))
    r = df.iloc[0]
    assert not desc
    assert r["compra_venda"] and r["natureza_codigo"] == 1
    assert r["setor"] == "004" and r["quadra"] == "048" and r["lote"] == "0543"
    assert r["sql_formatado"] == "004.048.0543-4"
    assert r["cep"] == "01520000"
    assert not r["na_planta"]
    assert r["tipo_imovel"] == "Apartamento"
    assert r["preco_m2"] == pytest.approx(5000)
    assert not r["abaixo_venal"]


def test_venda_na_planta_por_proporcao_minima():
    df, _ = limpar(_df(_linha(
        complemento="APTO 1021 TORRE 1", proporcao_transmitida_pct=0.21, fracao_ideal=1.0,
        area_construida_m2=1027.0, uso_codigo=50, uso_descricao="INDÚSTRIA",
        valor_venal_ref_proporcional=4000.0,
    )))
    r = df.iloc[0]
    assert r["na_planta"]
    assert r["tipo_imovel"] == "Apartamento"  # não "Galpão/Indústria"
    assert pd.isna(r["preco_m2"])  # sem R$/m²
    assert r["valor_transacao"] == 500_000  # mas com valor
    assert not r["abaixo_venal"]


def test_venda_na_planta_por_area_zero_e_vaga():
    df, _ = limpar(_df(_linha(
        complemento="VAGA 12", fracao_ideal=1.0, area_construida_m2=0.0, uso_codigo=0,
    )))
    assert df.iloc[0]["na_planta"]
    assert df.iloc[0]["tipo_imovel"] == "Vaga de garagem"


def test_terreno_nao_e_planta():
    df, _ = limpar(_df(_linha(
        complemento="LT 7 QD 151", fracao_ideal=1.0, area_construida_m2=0.0, uso_codigo=0,
        area_terreno_m2=250.0,
    )))
    r = df.iloc[0]
    assert not r["na_planta"]
    assert r["tipo_imovel"] == "Terreno"
    assert pd.isna(r["preco_m2"]) and r["preco_m2_terreno"] == pytest.approx(2000)


def test_parcial_normaliza_para_imovel_inteiro():
    df, _ = limpar(_df(_linha(proporcao_transmitida_pct=50.0, valor_transacao=250_000.0)))
    r = df.iloc[0]
    assert r["parcial"] and not r["na_planta"]
    assert r["valor_imovel_inteiro"] == pytest.approx(500_000)
    assert r["preco_m2"] == pytest.approx(5000)


def test_descartes():
    df, desc = limpar(_df(
        _linha(),
        _linha(problemas="desalinhada;valor_transacao", natureza="5835003"),
        _linha(sql=None),
        _linha(valor_transacao=0.0),
    ))
    assert len(df) == 1
    assert desc == {"linha desalinhada": 1, "SQL inválido": 1, "valor ausente/zero": 1}


def test_filtros_sql():
    w, p = Filtros(anos=[2025], incluir_na_planta=False).where()
    assert "not na_planta" in w and "compra_venda" in w and "not outlier" in w
    assert p == [2025]
    w, _ = Filtros(apenas_compra_venda=False, incluir_outliers=True).where()
    assert w == "true"
