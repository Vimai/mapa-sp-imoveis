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
- **Anos anteriores**: ainda não foram inspecionados. As colunas devem mudar (2006 a
  2018 vêm de outra pasta do site).
