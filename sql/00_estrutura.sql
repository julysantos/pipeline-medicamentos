CREATE SCHEMA IF NOT EXISTS medicamentos.landing
    COMMENT 'Arquivos como chegam das fontes (CSV e zip), sem transformação, organizados por fonte e partição de download ou competência';
CREATE SCHEMA IF NOT EXISTS medicamentos.bronze
    COMMENT 'Cópia fiel das fontes em tabelas Delta: todas as colunas como texto, mais data de ingestão e arquivo de origem.';
CREATE SCHEMA IF NOT EXISTS medicamentos.silver
    COMMENT 'Dados limpos e validados: tipos corrigidos, Expectations aplicadas, EANs normalizados e histórico de preços em SCD2';
CREATE SCHEMA IF NOT EXISTS medicamentos.gold
    COMMENT 'Tabelas prontas para consumo pelo ERP, como produto de referência, demanda do Farmácia Popular e consumo do SNGPC.';



CREATE VOLUME IF NOT EXISTS medicamentos.landing.fontes
    COMMENT 'Arquivos baixados pelo script de ingestão, mais o manifesto de downloads'