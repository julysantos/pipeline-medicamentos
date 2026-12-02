class TamanhoDivergenteError(Exception):
    """Exceção lançada quando o tamanho dos dados baixados não coincide com o valor de Content-Length."""
    def __init__(self, esperado: int, recebido: int):
        self.esperado = esperado
        self.recebido = recebido
        super().__init__(f"esperado {esperado} bytes (Content-Length), recebido {recebido}")