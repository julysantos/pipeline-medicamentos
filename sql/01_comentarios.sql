-- feito pelo Genie

SELECT COUNT(*) AS eans_em_multiplos_ggrem
FROM (
  SELECT ean
  FROM medicamentos.silver.cmed_ean
  WHERE ean IS NOT NULL AND ean != ''
  GROUP BY ean
  HAVING COUNT(DISTINCT codigo_ggrem) > 1
)

-- Tabelas
COMMENT ON TABLE medicamentos.silver.cmed_apresentacao IS
  'Apresentações de medicamentos da CMED/ANVISA, uma linha por código GGREM, com preços e flags de comercialização.';

COMMENT ON TABLE medicamentos.silver.cmed_ean IS
  'Códigos de barras (EAN) das apresentações da CMED em formato longo, uma linha por combinação de codigo_ggrem e ean.';

-- cmed_apresentacao
COMMENT ON COLUMN medicamentos.silver.cmed_apresentacao.codigo_ggrem IS
  'Código único da apresentação do medicamento, gerado pela CMED.';

COMMENT ON COLUMN medicamentos.silver.cmed_apresentacao.registro IS
  'Número de registro do produto na ANVISA.';

COMMENT ON COLUMN medicamentos.silver.cmed_apresentacao.pf_20 IS
  'Preço de fábrica calculado com ICMS de 20%.';

COMMENT ON COLUMN medicamentos.silver.cmed_apresentacao.pmc_20 IS
  'Preço máximo ao consumidor calculado com ICMS de 20%.';

COMMENT ON COLUMN medicamentos.silver.cmed_apresentacao.icms_0 IS
  'Indica (Sim/Não) se o produto se enquadra na tributação de ICMS 0%.';

COMMENT ON COLUMN medicamentos.silver.cmed_apresentacao.restricao_hospitalar IS
  'Indica (Sim/Não) se a comercialização é restrita a hospitais e clínicas.';

COMMENT ON COLUMN medicamentos.silver.cmed_apresentacao.data_download IS
  'Data em que o arquivo da CMED foi baixado da fonte oficial.';

COMMENT ON COLUMN medicamentos.silver.cmed_apresentacao.arquivo_origem IS
  'Caminho do arquivo original da CMED de onde a linha foi extraída.';

COMMENT ON COLUMN medicamentos.silver.cmed_apresentacao.data_ingestao IS
  'Data e hora da carga na camada bronze.';

-- cmed_ean
COMMENT ON COLUMN medicamentos.silver.cmed_ean.codigo_ggrem IS
  'Código único da apresentação do medicamento, gerado pela CMED.';

COMMENT ON COLUMN medicamentos.silver.cmed_ean.ean IS
  'Código de barras (EAN) da apresentação, extraído das colunas ean_1 a ean_3 da CMED.';