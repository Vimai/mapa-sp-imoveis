"""Monta os pontos do mapa: uma bolinha por local (lote/prédio) com as vendas daquele local.

Vários apartamentos do mesmo prédio caem na mesma coordenada; agrupar evita bolinhas
empilhadas e deixa o popup listar todas as vendas do prédio.
"""

from __future__ import annotations

import html
from dataclasses import dataclass

import duckdb
import pandas as pd

from itbi.db import Filtros

# Rampa sequencial azul (5 classes, claro -> escuro), validada com o validador do skill
# dataviz em modo ordinal sobre fundo claro. Cinza = sem R$/m² (venda na planta, terreno).
CORES = ["#86b6ef", "#5598e7", "#2a78d6", "#1c5cab", "#0d366b"]
COR_SEM_M2 = "#8a8984"
MAX_VENDAS_POPUP = 8

PRECISAO_ROTULO = {
    "lote": "lote exato",
    "endereco": "endereço do prédio",
    "endereco_aprox": "endereço aproximado",
    "quadra": "centro da quadra (~100 m)",
    "setor": "centro do setor (~1 km)",
}


MINUSCULAS = {"de", "da", "do", "das", "dos", "e"}


def nome_proprio(s: str) -> str:
    """'ALTO DE PINHEIROS' -> 'Alto de Pinheiros'."""
    palavras = str(s).lower().split()
    return " ".join(p if (i and p in MINUSCULAS) else p.capitalize() for i, p in enumerate(palavras))


@dataclass
class Pontos:
    linhas: list[list]  # [lat, lon, cor, raio, cabecalho_html, vendas, n_total]
    cortes: list[float]  # limites de R$/m² entre as classes de cor
    total_locais: int
    total_vendas: int


def _cortes(valores: pd.Series) -> list[float]:
    v = valores.dropna()
    if len(v) < len(CORES):
        return []
    return [float(v.quantile(q)) for q in (0.2, 0.4, 0.6, 0.8)]


def _cor(m2: float | None, cortes: list[float]) -> str:
    if m2 is None or pd.isna(m2) or not cortes:
        return COR_SEM_M2
    for i, c in enumerate(cortes):
        if m2 < c:
            return CORES[i]
    return CORES[-1]


def montar_pontos(con: duckdb.DuckDBPyConnection, f: Filtros, max_locais: int) -> Pontos:
    where, params = f.where()
    agg = con.execute(f"""
        with v as (
            select * from transacoes where {where} and lat is not null
        )
        select lat, lon,
               any_value(logradouro) logradouro, any_value(numero) numero,
               any_value(distrito) distrito, any_value(geo_precisao)::varchar precisao,
               count(*) n,
               median(preco_m2) m2,
               max(data_transacao) ultima,
               list([
                   coalesce(strftime(data_transacao, '%d/%m/%Y'), '?'),
                   valor_transacao::varchar,
                   coalesce(round(preco_m2)::varchar, ''),
                   case when na_planta then '' else coalesce(round(area_construida_m2)::varchar, '') end,
                   tipo_imovel,
                   coalesce(complemento, ''),
                   case when na_planta then 'na planta' when parcial then
                        'parte (' || round(proporcao_transmitida_pct, 1)::varchar || '%)' else '' end,
                   case when compra_venda then '' else natureza_descricao end,
                   coalesce(tipo_financiamento, ''),
                   sql_formatado
               ] order by data_transacao desc nulls last)[1:{MAX_VENDAS_POPUP}] vendas
        from v
        group by lat, lon
        order by ultima desc nulls last
    """, params).df()

    total_locais = len(agg)
    total_vendas = int(agg["n"].sum()) if total_locais else 0
    agg = agg.head(max_locais)
    cortes = _cortes(agg["m2"])

    linhas = []
    for r in agg.itertuples(index=False):
        numero = "" if pd.isna(r.numero) or r.numero == 99999 else f", {int(r.numero)}"
        cab = (
            f"<b>{html.escape(str(r.logradouro or ''))}{numero}</b><br>"
            f"<span class='muted'>{html.escape(nome_proprio(r.distrito or ''))} · "
            f"{PRECISAO_ROTULO.get(r.precisao, r.precisao)}</span>"
        )
        vendas = [[html.escape(str(x)) if x is not None else "" for x in venda] for venda in r.vendas]
        raio = 5 if r.n == 1 else min(5 + 1.5 * (r.n ** 0.5), 14)
        linhas.append([
            round(float(r.lat), 6), round(float(r.lon), 6), _cor(r.m2, cortes), round(raio, 1),
            cab, vendas, int(r.n),
        ])
    return Pontos(linhas, cortes, total_locais, total_vendas)


# Callback do FastMarkerCluster: cria um círculo por local e monta o popup no clique
# (o HTML do popup só é gerado quando o usuário clica, para o mapa carregar rápido).
CALLBACK_JS = """
function (row) {
  var m = L.circleMarker(new L.LatLng(row[0], row[1]), {
    radius: row[3], color: '#fcfcfb', weight: 2, fillColor: row[2], fillOpacity: 0.9
  });
  m.bindPopup(function () {
    var brl = function (v) {
      var n = Number(v);
      return isNaN(n) || v === '' ? '' : 'R$ ' + n.toLocaleString('pt-BR', {maximumFractionDigits: 0});
    };
    var h = '<div class="pp">' + row[4];
    h += '<div class="muted">' + row[6] + (row[6] == 1 ? ' venda' : ' vendas') + '</div>';
    for (var i = 0; i < row[5].length; i++) {
      var v = row[5][i];
      h += '<div class="venda"><div class="topo"><span class="valor">' + brl(v[1]) + '</span>'
         + '<span class="muted">' + v[0] + '</span></div>';
      var det = [];
      if (v[2]) det.push(brl(v[2]) + '/m²');
      if (v[3] && v[3] !== '0.0') det.push(Number(v[3]).toLocaleString('pt-BR') + ' m²');
      det.push(v[4]);
      if (v[5]) det.push(v[5]);
      h += '<div>' + det.join(' · ') + '</div>';
      var extra = [v[6], v[7], v[8]].filter(function (x) { return x; });
      if (extra.length) h += '<div class="muted">' + extra.join(' · ') + '</div>';
      h += '<div class="muted sql">SQL ' + v[9] + '</div></div>';
    }
    if (row[6] > row[5].length) {
      h += '<div class="muted">+ ' + (row[6] - row[5].length) + ' vendas mais antigas</div>';
    }
    return h + '</div>';
  }, {maxWidth: 340, maxHeight: 360});
  return m;
};
"""

# Clusters neutros (não competem com a escala azul de R$/m²); tamanho cresce com a contagem.
CLUSTER_JS = """
function (cluster) {
  var n = cluster.getChildCount();
  var s = n < 10 ? 28 : n < 100 ? 34 : n < 1000 ? 42 : 50;
  var txt = n < 1000 ? n : (n / 1000).toFixed(n < 10000 ? 1 : 0).replace('.', ',') + ' mil';
  return L.divIcon({
    html: '<div class="cl" style="width:' + s + 'px;height:' + s + 'px">' + txt + '</div>',
    className: 'cl-wrap', iconSize: L.point(s, s)
  });
}
"""

POPUP_CSS = """
<style>
.leaflet-popup-content { margin: 10px 12px; font: 13px/1.4 system-ui, sans-serif; color: #0b0b0b; }
.pp .muted { color: #52514e; font-size: 12px; }
.pp .venda { border-top: 1px solid #e6e5e0; margin-top: 6px; padding-top: 6px; }
.pp .topo { display: flex; justify-content: space-between; gap: 8px; align-items: baseline; }
.pp .valor { font-weight: 600; font-size: 14px; }
.pp .sql { font-variant-numeric: tabular-nums; }
.cl-wrap { background: transparent; }
.cl { display: flex; align-items: center; justify-content: center; border-radius: 50%;
      background: rgba(252, 252, 251, 0.92); border: 2px solid #52514e; color: #0b0b0b;
      font: 600 12px system-ui, sans-serif; box-shadow: 0 1px 3px rgba(0,0,0,.25); }
</style>
"""


