# Databricks notebook source
# /// script
# [tool.databricks.environment]
# environment_version = "6"
# ///
import re
import unicodedata
from pyspark.sql import functions as F

LANDING = "/Volumes/medicamentos/landing/fontes"

def normalizar_coluna(nome: str) -> str:
    nome = unicodedata.normalize("NFKD", nome)
    nome = nome.encode("ASCII", "ignore").decode("ASCII")
    nome = nome.lower()
    nome = re.sub(r"[^a-z0-9]+", "_", nome)
    nome = nome.strip("_")
    return nome
    
assert normalizar_coluna("CÓDIGO GGREM") == "codigo_ggrem"
assert normalizar_coluna("PF 17,5 %  ALC") == "pf_17_5_alc"
assert normalizar_coluna("\ufeffSUBSTÂNCIA") == "substancia"

def ler_fonte(fonte: str, encoding: str):
    df = (
        spark.read
        .option("header", True)
        .option("sep", ";")
        .option("encoding", encoding)
        .option("multiLine", True)
        .csv(f"{LANDING}/{fonte}")
    )
    df = df.select("*", F.col("_metadata.file_path").alias("arquivo_origem"))  # _metadata.file_path com o nome arquivo_origem
    df = df.withColumn("data_ingestao", F.current_timestamp())
    return df.toDF(*[normalizar_coluna(c) for c in df.columns])

def gravar_bronze(df, tabela: str):
    (
        df.write
        .format("delta")
        .mode("overwrite")
        .option("overwriteSchema", True)
        .saveAsTable(tabela)
    )

# COMMAND ----------

df_cmed = ler_fonte("cmed", "UTF-8")
gravar_bronze(df_cmed, "medicamentos.bronze.cmed")

bronze_cmed = spark.table("medicamentos.bronze.cmed")
print("linhas:", bronze_cmed.count())
print("colunas:", len(bronze_cmed.columns))
print("ggrem distintos:", bronze_cmed.select("codigo_ggrem").distinct().count())
bronze_cmed.printSchema()

# COMMAND ----------

df_registro = ler_fonte("registro", "ISO-8859-1")
gravar_bronze(df_registro, "medicamentos.bronze.registro")

bronze_registro = spark.table("medicamentos.bronze.registro")
print("colunas:", len(bronze_registro.columns))
bronze_registro.groupBy("data_download").count().orderBy("data_download").show()
bronze_registro.select("categoria_regulatoria").distinct().show(20, truncate=False)
