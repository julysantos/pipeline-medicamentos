# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
from pyspark.sql import functions as f

def snapshot_atual(tabela: str):
  df = spark.table(tabela)
  ultima = df.agg(f.max("data_download")).first()[0]
  df_filtrado = df.filter(f.col("data_download") == ultima)
  return df_filtrado
  
cmed = snapshot_atual("medicamentos.bronze.cmed") 


# COMMAND ----------

def para_decimal(coluna: str):
    return f.regexp_replace(
        f.regexp_replace(f.col(coluna), r"\*$", ""),
        ",",
        ".",
    ).cast("decimal(12,2)")

cmed.filter(f.col("pf_20").endswith("*")).select("pf_20", para_decimal("pf_20").alias("convertido")).show(5)

# COMMAND ----------

colunas_preco = [c for c in cmed.columns if c.startswith(("pf_", "pmc_"))]
assert len(colunas_preco) == 52

apresentacao = (
    cmed
    .withColumns({c: para_decimal(c) for c in colunas_preco})
    .withColumn(
        "registro",
        f.when(
            f.length(f.trim(f.col("registro"))) == 13,
            f.trim(f.col("registro")),
        )
    )  
)
    
def gravar_silver(df, tabela: str, mudar_schema: bool = False):
    (
        df.write
        .format("delta")
        .mode("overwrite")
        .option("overwriteSchema", mudar_schema)
        .saveAsTable(tabela)
    )

# COMMAND ----------

ean = (
    cmed
    .select("codigo_ggrem", f.explode(f.array("ean_1", "ean_2", "ean_3")).alias("ean"))
    .withColumn("ean", f.trim(f.col("ean")))
    .filter(f.col("ean").rlike(r"^\d+$")).filter(~f.col("ean").rlike(r"^(\d)\1+$"))
)

d = f.lpad("ean", 14, "0")
soma = sum(
    f.substring(d, i + 1, 1).cast("int") * (3 if i % 2 == 0 else 1)
    for i in range(14)
)
ean = ean.withColumn("ean_valido", (soma % 10) == 0)

# COMMAND ----------

def checar(nome: str, falhas: int, critica: bool = True):
    if falhas == 0:
        print(f"{nome}: ok")
    elif critica:
        raise ValueError(f"{nome}: {falhas} falha(s)")
    else:
        print(f"AVISO: {nome}: {falhas} falha(s)")

# COMMAND ----------


checar("linhas", int(apresentacao.isEmpty()))
checar("colunas", int(len(apresentacao.columns) == 0))
checar(
    "ggrem distintos",
    apresentacao.count()
    - apresentacao.select("codigo_ggrem").distinct().count(),
)
apresentacao.printSchema()

apresentacao.groupBy("data_download").count().orderBy("data_download").show()
apresentacao.select(f.max(f.greatest(*colunas_preco)).alias("max_preco")).show()

# COMMAND ----------

checar("apresentações", int(apresentacao.isEmpty()))
checar("pf_20 nulo", apresentacao.filter(f.col("pf_20").isNull()).count())
checar("pmc_20 nulo sem restrição hospitalar", apresentacao.filter((f.col("restricao_hospitalar") != "Sim") & f.col("pmc_20").isNull()).count())
checar("registro nulo", apresentacao.filter(f.col("registro").isNull()).count(), critica=False)
checar("eans", int(ean.isEmpty()))
checar("par GGREM + EAN repetido", ean.count() - ean.distinct().count())
checar(
    "GGREM repetido",
    apresentacao.count() - apresentacao.select("codigo_ggrem").distinct().count(),
)
checar("EAN com dígito verificador errado", ean.filter(~f.col("ean_valido")).count(), critica=False)

# COMMAND ----------

gravar_silver(apresentacao, "medicamentos.silver.cmed_apresentacao")
gravar_silver(ean, "medicamentos.silver.cmed_ean")
