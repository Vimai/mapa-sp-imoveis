# Mapa SP Imóveis

Mapa interativo das transações imobiliárias da cidade de São Paulo, a partir das
[Guias de ITBI pagas](https://prefeitura.sp.gov.br/web/fazenda/w/acesso_a_informacao/31501)
publicadas pela Prefeitura.

Veja o planejamento completo em [PLANEJAMENTO.md](PLANEJAMENTO.md).

## Instalação

Requer o [uv](https://docs.astral.sh/uv/). Ele instala o Python 3.12 e as dependências:

```bash
uv sync
```

## Uso (pipeline)

```bash
uv run python -m itbi.download --anos 2025   # baixa os xlsx para data/raw/
uv run python -m itbi.ingest                 # xlsx -> parquet
uv run python -m itbi.clean                  # limpeza e R$/m²
uv run python -m itbi.db resumo --por ano --sem-planta   # relatório rápido
uv run python -m itbi.geosampa               # lotes/quadras/distritos do GeoSampa (1x, ~8 min)
uv run python -m itbi.geocode                # SQL/endereço -> coordenadas + distrito
uv run streamlit run app/streamlit_app.py    # abre o mapa
uv run pytest                                # testes
```

## Estrutura

```
data/raw/         planilhas baixadas (fora do git)
data/processed/   parquet limpo e geocodificado (fora do git)
data/geo/         camadas do GeoSampa (fora do git)
src/itbi/         pipeline de dados
app/              app Streamlit
tests/            testes
```
