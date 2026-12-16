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

assert snapshot_atual("medicamentos.bronze.registro").count() == 230352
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
    .filter(f.col("ean").rlike(r"^\d+$"))
)

# COMMAND ----------

gravar_silver(apresentacao, "medicamentos.silver.cmed_apresentacao")
gravar_silver(ean, "medicamentos.silver.cmed_ean")

# COMMAND ----------

silver_cmed_apresentacao = spark.table("medicamentos.silver.cmed_apresentacao")
print("linhas:", silver_cmed_apresentacao.count())
print("colunas:", len(silver_cmed_apresentacao.columns))
print("ggrem distintos:", silver_cmed_apresentacao.select("codigo_ggrem").distinct().count())
silver_cmed_apresentacao.printSchema()


print("colunas:", len(silver_cmed_apresentacao.columns))
silver_cmed_apresentacao.groupBy("data_download").count().orderBy("data_download").show()
silver_cmed_apresentacao.select(f.max(f.greatest(*colunas_preco)).alias("max_preco")).show()

# COMMAND ----------

silver_cmed_ean = spark.table("medicamentos.silver.cmed_ean")
print("apresentações:", silver_cmed_apresentacao.count())
print("pf_20 nulo:", silver_cmed_apresentacao.filter(f.col("pf_20").isNull()).count())
print("pmc_20 nulo:", silver_cmed_apresentacao.filter(f.col("pmc_20").isNull()).count())
print("registro nulo:", silver_cmed_apresentacao.filter(f.col("registro").isNull()).count())
print("eans:", silver_cmed_ean.count())
print(
    "pares distintos:",
    silver_cmed_apresentacao
    .join(silver_cmed_ean, "codigo_ggrem")
    .select("codigo_ggrem", "ean")
    .distinct()
    .count(),
)
