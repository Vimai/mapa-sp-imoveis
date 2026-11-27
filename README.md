# Mapa SP Imóveis

Mapa interativo das vendas de imóveis na cidade de São Paulo, montado a partir das
[Guias de ITBI pagas](https://prefeitura.sp.gov.br/web/fazenda/w/acesso_a_informacao/31501)
que a Prefeitura publica, com dados de 2006 até hoje.

O app tem quatro abas:
- **Mapa de vendas:** cada venda vira uma bolinha colorida pelo R$/m². Clicando nela, um
  popup mostra o valor, a data, a área, o tipo e o complemento de cada venda daquele
  prédio ou lote.
- **Regiões:** mapa dos 96 distritos ou das 32 subprefeituras, colorido por R$/m²
  mediano, número de vendas ou valor mediano. Tem um ranking com a variação contra o ano
  anterior e um mapa de calor opcional com a densidade de vendas.
- **Evolução:** R$/m² mediano e número de vendas ao longo de todo o histórico, anual ou
  mensal, comparando até 4 regiões com a cidade toda.
- **Tabela:** as vendas filtradas, com exportação para CSV.

Os filtros da barra lateral (ano, mês, tipo, distrito, faixa de valor, vendas na planta,
outliers) valem para todas as abas.

- Planejamento: [PLANEJAMENTO.md](PLANEJAMENTO.md)
- O que tem nos dados e as pegadinhas: [docs/dados_itbi.md](docs/dados_itbi.md)

---

## 1. Pré-requisitos

| Ferramenta | Para quê | Como instalar (Windows) |
|---|---|---|
| [Git](https://git-scm.com/) | clonar o repositório | `winget install --id Git.Git -e --source winget` |
| [uv](https://docs.astral.sh/uv/) | instalar o Python 3.12 e as dependências | `winget install --id astral-sh.uv -e --source winget` |

No macOS ou Linux, instale o uv com `curl -LsSf https://astral.sh/uv/install.sh | sh`.

Não é preciso instalar o Python: o uv baixa a versão certa, definida em `.python-version`.
Depois de instalar o uv, **abra um terminal novo** para ele entrar no PATH.

## 2. Instalação

```bash
git clone https://github.com/Vimai/mapa-sp-imoveis.git
cd mapa-sp-imoveis
uv sync
```

O `uv sync` cria o ambiente virtual `.venv/` e instala tudo o que está em `uv.lock`,
incluindo as ferramentas de desenvolvimento (pytest e ruff).

> **Erro de certificado** (`invalid peer certificate: UnknownIssuer`)? Isso acontece
> quando um antivírus ou proxy inspeciona o HTTPS. Faça o uv usar os certificados do
> sistema criando `%APPDATA%\uv\uv.toml` (no Windows) ou `~/.config/uv/uv.toml` com
> esta linha:
> ```toml
> system-certs = true
> ```
> O código do projeto já usa os certificados do sistema nos downloads (via `truststore`).

## 3. Gerar os dados (primeira vez)

Os dados **não vão para o git** porque são grandes. É preciso gerá-los localmente uma
vez. Rode os comandos em ordem:

```bash
# 1) Baixa as planilhas da Prefeitura para data/raw/ (cerca de 15 a 50 MB por ano)
uv run python -m itbi.download --listar            # mostra os anos disponíveis
uv run python -m itbi.download --anos 2019-2026    # ou "todos", ou "2025"

# 2) Converte para parquet (cerca de 10 s por ano)
uv run python -m itbi.ingest

# 3) Limpa e calcula R$/m², vendas na planta e outliers (cerca de 1 s por ano)
uv run python -m itbi.clean

# 4) Baixa o mapa de lotes do GeoSampa: só uma vez, cerca de 8 min e 80 MB em data/geo/
uv run python -m itbi.geosampa

# 5) Localiza cada venda no mapa e atribui o distrito (cerca de 1 s por ano)
uv run python -m itbi.geocode
```

Para começar rápido, use só um ano (`--anos 2025`) no passo 1. Os passos seguintes
processam todos os anos que estiverem baixados.

## 4. Abrir o mapa

```bash
uv run streamlit run app/streamlit_app.py
```

O app abre no navegador em **http://localhost:8501**. Para parar o servidor, use
`Ctrl+C` no terminal.

Dicas de uso:
- Com o ano inteiro e sem outros filtros, o mapa mostra os 15 mil locais com venda
  mais recente. Filtre por **distrito** ou **mês** para ver todos, ou aumente o
  limite na barra lateral.
- Desmarque **"Incluir vendas na planta"** para que as médias comparem só imóveis
  prontos. Lançamentos não têm área no cadastro, então não têm R$/m².
- O seletor de camadas, no canto superior direito do mapa, troca o mapa cinza pelo
  OpenStreetMap.

## 5. Atualizar com os dados novos

A Prefeitura atualiza a planilha do ano corrente todo mês. Para trazer os dados novos:

```bash
uv run python -m itbi.download --anos 2026     # só baixa se o arquivo mudou
uv run python -m itbi.ingest --anos 2026
uv run python -m itbi.clean --anos 2026
uv run python -m itbi.geocode --anos 2026
```

O mapa de lotes (`itbi.geosampa`) só precisa ser baixado de novo de vez em quando, para
pegar os lotes e condomínios novos. Para isso, apague `data/geo/cache/` e rode o
comando outra vez.

## 6. Relatórios no terminal

```bash
uv run python -m itbi.db resumo --por ano --sem-planta
uv run python -m itbi.db resumo --por distrito --anos 2025 --sem-planta --minimo 300
uv run python -m itbi.db resumo --por tipo_imovel --anos 2025
```

O agrupamento (`--por`) pode ser `ano`, `mes_ref`, `tipo_imovel`, `distrito`,
`subprefeitura`, `regiao`, `natureza_descricao`, `setor`, `cep`, `bairro` ou
`geo_precisao`.

## 7. Desenvolvimento

```bash
uv run pytest           # testes
uv run ruff check .     # lint
uv add <pacote>         # nova dependência (atualiza pyproject.toml e uv.lock)
```

## Estrutura

```
src/itbi/
  download.py   fase 1: acha os links na página da Prefeitura e baixa os xlsx
  ingest.py     fase 2: xlsx (abas mensais) -> parquet tipado
  clean.py      fase 3: natureza, tipo de imóvel, venda na planta, R$/m², outliers
  geosampa.py   baixa lotes, quadras, distritos e subprefeituras (WFS do GeoSampa)
  geocode.py    fase 4: SQL/endereço -> lat/lon + distrito
  regioes.py    fase 6: agregados por distrito/subprefeitura e séries no tempo
  db.py         consultas DuckDB e filtros (usado pelo app e pelos relatórios)
  mapa.py       monta as bolinhas e os popups do mapa
app/streamlit_app.py   o app
tests/                 testes
docs/dados_itbi.md     dicionário de dados e achados

data/                  (fora do git, gerado pelos comandos acima)
  raw/                 xlsx baixados + manifest.json
  processed/bruto/     parquet tipado              (ingest)
  processed/transacoes/ parquet limpo              (clean)
  processed/final/     parquet com coordenadas     (geocode) <- o app lê daqui
  geo/                 lotes, quadras, distritos   (geosampa)
```

## Fontes dos dados
- **Transações:** Secretaria da Fazenda de SP, Guias de ITBI pagas (uma planilha por
  ano, uma aba por mês).
- **Mapa de lotes, quadras e distritos:** [GeoSampa](https://geosampa.prefeitura.sp.gov.br/),
  por meio do serviço WFS público.
- **Mapa base:** Esri World Light Gray Canvas e OpenStreetMap.
