# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
from pyspark.sql import Window, functions as f

def snapshot_atual(tabela: str):
  df = spark.table(tabela)
  ultima = df.agg(f.max("data_download")).first()[0]
  df_filtrado = df.filter(f.col("data_download") == ultima)
  return df_filtrado

# COMMAND ----------

# 1. Uma linha por registro
registro = snapshot_atual("medicamentos.bronze.registro")
situacao = (
    registro
    .filter(f.col("numero_registro_produto").isNotNull())   # número do registro não nulo
    .groupBy("numero_registro_produto")
    .agg(
        f.array_join(
            f.array_sort(f.collect_set("situacao_registro")), " e "
        ).alias("situacao_registro")
    )
)
# conferindo se situacao tem *exatamente* uma linha por registro antes de executar os joins
assert situacao.count() == situacao.select("numero_registro_produto").distinct().count()

# COMMAND ----------

# 2. EAN + dados da apresentação
cmed = spark.table("medicamentos.silver.cmed_apresentacao").select(
    "codigo_ggrem", "registro", "produto", "apresentacao",
    "laboratorio", "pmc_20", "restricao_hospitalar", "data_download",
)
base = (
    spark.table("medicamentos.silver.cmed_ean")
    .join(cmed, "codigo_ggrem", "inner")
    .withColumn("registro_produto", f.substring("registro", 1, 9))  # 9 primeiros dígitos
)

print("linhas:", base.count())
base.select("ean", "registro", "registro_produto").show(5, truncate=False)

# COMMAND ----------

janela = Window.partitionBy("ean")
produto = (
    base
    .join(situacao, f.col("registro_produto") == f.col("numero_registro_produto"), "left")
    .withColumn("situacao_registro", f.coalesce(f.col("situacao_registro"), f.lit("Não encontrado")))
    .withColumn("ean_ambiguo", f.count("*").over(janela) > 1)
    .select(
        "ean", "codigo_ggrem", "registro", "situacao_registro", "ean_ambiguo",
        "ean_valido","produto", "apresentacao", "laboratorio",
        "pmc_20", "restricao_hospitalar", "data_download",
    )
)

# COMMAND ----------

print("linhas:", produto.count())
print("eans distintos:", produto.select("ean").distinct().count())
produto.filter("ean_ambiguo").agg(
    f.count("*").alias("linhas"), f.countDistinct("ean").alias("eans")
).show()
produto.groupBy("situacao_registro").count().show()

# COMMAND ----------

def checar(nome: str, falhas: int, critica: bool = True):
    if falhas == 0:
        print(f"{nome}: ok")
    elif critica:
        raise ValueError(f"{nome}: {falhas} falha(s)")
    else:
        print(f"AVISO: {nome}: {falhas} falha(s)")

# COMMAND ----------

total_ean = spark.table("medicamentos.silver.cmed_ean").count()

checar("gold vazia", int(produto.isEmpty()))
checar("linhas diferentes da cmed_ean", abs(produto.count() - total_ean))
checar("par GGREM + EAN repetido", produto.count() - produto.select("codigo_ggrem", "ean").distinct().count())
checar("situação não encontrada", produto.filter(f.col("situacao_registro") == "Não encontrado").count(), critica=False)

# COMMAND ----------

(
    produto.write
    .format("delta")
    .mode("overwrite")
    .saveAsTable("medicamentos.gold.produto_referencia")
)

gold = spark.table("medicamentos.gold.produto_referencia")
print("linhas gravadas:", gold.count())
gold.groupBy("ean_valido").count().show()
gold.filter("ean_ambiguo").orderBy("ean").show(6, truncate=False)
