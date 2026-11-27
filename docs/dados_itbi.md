# Dados de ITBI: o que tem nos arquivos

Fonte: [Guias de ITBI pagas](https://prefeitura.sp.gov.br/web/fazenda/w/acesso_a_informacao/31501).
Esta análise usou o arquivo de **2025** (baixado em 27/11/2026, 46,7 MB).

## Estrutura do arquivo
- 12 abas mensais (`JAN-2025` a `DEZ-2025`), com cerca de **230 mil linhas** no ano
  (14 mil a 24 mil por mês).
- 4 abas de referência: `LEGENDA`, `EXPLICAÇÕES` (dicionário de dados), `Tabela de USOS`
  e `Tabela de PADRÕES`.
- Cabeçalho na linha 1 e **28 colunas**. Algumas abas têm uma 29ª coluna sem nome, com
  lixo em poucas linhas.
- O mês da aba é o mês do **pagamento**. A `Data de Transação` pode ser de meses ou
  anos antes.

## Colunas (2025)
| # | Coluna | Origem | Observações |
|---|---|---|---|
| 1 | N° do Cadastro (SQL) | DTI | 11 dígitos: setor (3) + quadra (3) + lote (4) + dígito verificador (1). Vem **numérico**, sem os zeros à esquerda, então é preciso completar com zeros (`zfill(11)`) |
| 2 | Nome do Logradouro | IPTU (via SQL) | |
| 3 | Número | IPTU | |
| 4 | Complemento | IPTU | Apto, bloco, torre |
| 5 | Bairro | IPTU | Às vezes traz o nome do condomínio |
| 6 | Referência | IPTU | |
| 7 | CEP | IPTU | Numérico, sem zero à esquerda |
| 8 | Natureza de Transação | DTI | `"1.Compra e venda"` (~90%), `"12.Dação em pagamento"`, `"4.Arrematação"`... |
| 9 | Valor de Transação (declarado pelo contribuinte) | DTI | R$ |
| 10 | Data de Transação | DTI | Data da escritura ou do contrato |
| 11 | Valor Venal de Referência | Sistema | VVR do imóvel inteiro (às vezes do lote/condomínio todo) |
| 12 | Proporção Transmitida (%) | DTI | |
| 13 | Valor Venal de Referência (proporcional) | Calculado | VVR × proporção |
| 14 | Base de Cálculo adotada | Calculado | Maior valor entre a transação e o VVR proporcional |
| 15 | Tipo de Financiamento | DTI | SFH, MCMV, consórcio... (só em compra e venda) |
| 16 | Valor Financiado | DTI | |
| 17 | Cartório de Registro | DTI | |
| 18 | Matrícula do Imóvel | DTI | |
| 19 | Situação do SQL | IPTU | `Ativo Predial`, `Ativo Territorial`, `Cancelado ...`, `Não_Existe_Exercício` |
| 20 | Área do Terreno (m2) | IPTU | Em condomínio é a área do **lote inteiro** |
| 21 | Testada (m) | IPTU | |
| 22 | Fração Ideal | IPTU | Fração da unidade no condomínio (1 = não está em condomínio) |
| 23 | Área Construída (m2) | IPTU | Área da unidade incluindo a parte das áreas comuns. **Fica 0 quando o imóvel ainda é terreno no cadastro** |
| 24-25 | Uso (IPTU) + descrição | IPTU | Ver a aba `Tabela de USOS` |
| 26-27 | Padrão (IPTU) + descrição | IPTU | Ver a aba `Tabela de PADRÕES` (10-15 residencial horizontal, 20-25 vertical...) |
| 28 | ACC (IPTU) | IPTU | Ano de construção corrigido |

## Pegadinhas para as fases 2 a 4
- **Os dados do IPTU são do exercício atual**, não da data da venda. Na venda de um
  apartamento na planta, o SQL ainda aparece como terreno (área construída 0, uso
  "TERRENO"). Nesses casos não dá para calcular o R$/m² com a área construída.
- **Há linhas desalinhadas**: por exemplo, uma data na coluna "Situação do SQL" e um valor
  na 29ª coluna. Validar os tipos e descartar ou registrar essas linhas.
- **SQL de apartamento novo**: pode ainda apontar para o lote-mãe (o terreno do
  empreendimento).
## Comparação entre anos (2006, 2010, 2015, 2019, 2022, 2025)
- **O layout é idêntico** em todos: 28 colunas, na mesma ordem, com o cabeçalho na
  linha 1. Por isso a ingestão mapeia as colunas pela **posição** e confere os nomes.
- Em 2019 e 2022 a coluna 27 ("Descrição do padrão") vem com o nome errado,
  `ACC (IPTU)` repetido. O conteúdo está correto.
- A `Proporção Transmitida (%)` está sempre em **percentual**: `100` é o imóvel inteiro e
  `0.01` é 0,01%.

| Ano | Linhas | Compra e venda | Mediana do valor (C&V) | C&V com área construída 0 |
|---|---:|---:|---:|---:|
| 2006 | 112.758 | 102.450 | R$ 75 mil | 2.128 |
| 2010 | 127.970 | 115.863 | R$ 130 mil | 2.401 |
| 2015 | 86.935 | 74.354 | R$ 260 mil | 1.607 |
| 2019 | 105.407 | 92.785 | R$ 300 mil | 3.621 |
| 2022 | 163.903 | 147.958 | R$ 301 mil | 25.350 |
| 2025 | 230.525 | 205.844 | R$ 343 mil | 37.620 |

- **A área construída 0 dispara a partir de 2022**: são vendas na planta, em que o SQL
  ainda é o terreno do empreendimento. Em 2025 isso atinge cerca de 18% das vendas, e
  nesses casos é preciso outra forma de estimar o R$/m², ou deixar sem.
- **Linhas desalinhadas**: há poucas (7 em 2025), deslocadas uma coluna para a esquerda.
  Ficam marcadas com `problemas = "desalinhada;..."` e são descartadas na limpeza.
- **`Data de Transação`** pode ser muito antiga (há datas de 1994): são contratos antigos
  só agora registrados.

## Vendas na planta (achado da fase 3)
Na venda de um apartamento em lançamento, a DTI usa o **SQL do terreno inteiro do
empreendimento**. Nesse caso:
- a `Proporção Transmitida` é minúscula (ex.: 0,01% a 0,5%);
- a fração ideal é 1, e a área, o uso e o valor venal são do **imóvel antigo** do lote
  (indústria, escola, loja...);
- o mesmo SQL aparece em centenas de vendas por ano (até 1.280 em 2025).

Regra usada (`clean.py`, coluna `na_planta`):
`proporção < 1%`  **ou**  (complemento de unidade (AP, TORRE, BL, VAGA...) **e** fração
ideal = 1 **e** (área construída = 0 **ou** proporção < 100%)).

| Ano | Compra e venda | Na planta |
|---|---:|---:|
| 2006 | 102.450 | 1.129 (1%) |
| 2019 | 92.779 | 5.699 (6%) |
| 2022 | 147.957 | 46.876 (32%) |
| 2025 | 205.844 | 87.455 (42%) |

Essas vendas **aparecem no mapa com o valor**, mas **sem R$/m²**. O tipo de imóvel é
inferido pelo complemento. Para médias e relatórios, elas podem ser excluídas com
`Filtros(incluir_na_planta=False)` ou com `--sem-planta` na linha de comando.

## Outras observações da limpeza
- **`bairro` não serve para agregar**: em 2025, 38% vem vazio e muitos valores são
  "TORRE 1", "TORRE A"... As médias por região vão usar o **distrito**, obtido da
  geolocalização (fase 4).
- **R$/m²** usa a área construída do IPTU, que **inclui a parte das áreas comuns**. Por
  isso fica abaixo do R$/m² "de anúncio", que usa a área privativa.
- **Transmissão parcial** (1% a 99%, como herança ou divórcio): o valor é normalizado
  para o imóvel inteiro (`valor_imovel_inteiro`) antes de calcular o R$/m².
- **Outliers** (`outlier`): valor abaixo de R$ 1.000, ou R$/m² fora dos percentis 0,5% a
  99,5% do ano. São marcados e não removidos. Em 2006 e 2010 há mais casos (cerca de 3%),
  quase todos com valor abaixo de R$ 1.000.

## Geolocalização (fase 4)
Fonte: WFS do GeoSampa (`https://wfs.geosampa.prefeitura.sp.gov.br/geoserver/ows`):
- `geoportal:lote_cidadao`: 1.688.170 lotes. Guardamos 1 ponto interno por lote, com
  setor, quadra, lote, condomínio e endereço.
- `geoportal:quadra_fiscal`: cerca de 64 mil quadras (subquadras unidas).
- `geoportal:distrito_municipal` (96) e `geoportal:subprefeitura` (32).

**Condomínios** aparecem na camada como **um polígono só** (lote `0000`, condomínio `01`,
`02`...). O SQL de cada unidade não existe ali, por isso a busca também é feita pelo
endereço. Muitas vezes o polígono do condomínio vem **sem número**, e nas vendas na
planta o lote antigo já virou um condomínio novo, por isso existe o nível
`endereco_aprox`.

Resultado (`geo_precisao`, compra e venda):

| Ano | lote | endereco | endereco_aprox | quadra | setor |
|---|---:|---:|---:|---:|---:|
| 2006 | 28,3% | 53,6% | 12,8% | 5,2% | 0,1% |
| 2015 | 24,9% | 60,0% | 10,8% | 4,3% | 0,0% |
| 2022 | 18,2% | 56,2% | 15,0% | 10,6% | 0,0% |
| 2025 | 33,0% | 42,2% | 14,5% | 10,1% | 0,2% |

Nenhuma venda ficou sem localização. De 85% a 95% caem no lote ou no prédio, e o resto
cai no centro da quadra (cerca de 100 m de erro). Nos anos recentes há mais casos no
nível de quadra, por causa dos lançamentos cujo lote ainda não aparece como condomínio
no GeoSampa.

## Histórico completo (2006 a 2026)
Com todos os anos carregados, são **2,6 milhões de transações** (2,4 milhões de compra
e venda). Variações de layout encontradas e tratadas na ingestão:
- **2024**: as abas `JAN-2024` e `OUT-2024` vêm **sem cabeçalho**, com os dados a partir
  da linha 1. Elas são lidas com o mesmo layout das outras abas do arquivo, que é
  conferido pelas abas que têm cabeçalho.
- **2026**: na aba `FEV-2026`, a coluna 27 vem com erro de digitação ("Descrição do
  pardão").
- **2026 está incompleto** (10 meses, até outubro). No gráfico anual de número de vendas,
  esse ano é omitido para não parecer uma queda.
- As vendas na planta crescem a partir de 2019: 6% em 2019, 31 mil (20%) em 2021 e
  80 mil (41%) em 2024.
