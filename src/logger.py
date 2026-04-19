import logging
import sys
from logging.handlers import TimedRotatingFileHandler, QueueHandler, QueueListener
from queue import Queue

class SafeLogger(TimedRotatingFileHandler):
    """Handler igual ao original, mas cria novo arquivo se ocorrer falha de permissão/IO na abertura ou na escrita."""
    def _safe_new_filename(self):
        # Gera nome no formato: original + ".2.{data}"
        # Ex.: "app.log" -> "app.log.2.20260309-141800"
        import os
        from datetime import datetime
        base, ext = os.path.splitext(self.baseFilename)
        ts = datetime.now().strftime("%Y-%m-%d")
        return f"{base}{ext}.2.{ts}"

    def _open(self):
        # Cobre falha logo na abertura (com delay=True a abertura ocorre no primeiro emit)
        try:
            return super()._open()
        except (PermissionError, OSError):
            # Redireciona para um novo arquivo e tenta novamente
            self.baseFilename = self._safe_new_filename()
            return super()._open()

    def emit(self, record):
        # Cobre falha durante a escrita/rotação
        try:
            super().emit(record)
        except (PermissionError, OSError, ValueError):
            try:
                # Fecha stream atual (se houver) e aponta para um novo arquivo
                if getattr(self, "stream", None):
                    try:
                        self.stream.close()
                    except Exception:
                        pass
                    self.stream = None
                self.baseFilename = self._safe_new_filename()
                super().emit(record)
            except Exception:
                # Último recurso: não deixar o sistema cair; envia para stderr
                try:
                    import sys as _sys
                    logging.StreamHandler(stream=_sys.stderr).emit(record)
                except Exception:
                    pass

class ExecutionContextFilter(logging.Filter):
    """
    Mantém o mesmo comportamento original: injeta `execution_id` no record.
    Use uma ÚNICA instância deste filtro nos handlers para evitar inconsistências.
    """
    current_execution_id = 0

    def filter(self, record: logging.LogRecord) -> bool:
        record.execution_id = self.current_execution_id
        return True


def setup_logging(log_file: str):
    """
    Configura logging com:
      - Console primeiro (visibilidade mesmo se arquivo travar).
      - Escrita em arquivo via QueueHandler/QueueListener (thread única).
      - TimedRotatingFileHandler com delay=True (abre o arquivo apenas quando necessário).
      - Mesmo formato de mensagem utilizado por você.

    IMPORTANTE:
      - `log_file` é decidido no main (mantido).
      - Retorna (logger, listener). Chame `listener.stop()` no shutdown.
    """
    # Root logger
    logger = logging.getLogger()
    logger.setLevel(logging.INFO)

    # Remove handlers antigos (evita duplicação ao chamar setup mais de uma vez)
    for h in list(logger.handlers):
        logger.removeHandler(h)

    formatter = logging.Formatter(
        fmt='%(asctime)s | Boot-%(execution_id)s | %(levelname)s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    # Uma ÚNICA instância do filtro compartilhada pelos handlers
    ctx_filter = ExecutionContextFilter()

    # --- Console (direto) ---
    ch = logging.StreamHandler(stream=sys.stdout)
    ch.setLevel(logging.INFO)
    ch.setFormatter(formatter)
    ch.addFilter(ctx_filter)

    # --- Arquivo (via fila + listener) ---
    # Usamos TimedRotatingFileHandler com rotação diária e delay=True:
    # - delay=True evita abrir arquivo desnecessariamente e reduz chance de lock.
    # - Se você não quiser rotação, mantenha assim mesmo; a rotação diária é segura e comum.
    fh = SafeLogger(
        filename=log_file,
        when="midnight",      # rotação diária
        interval=1,
        backupCount=7,        # mantém 7 dias de histórico (ajuste se preferir)
        encoding="utf-8",
        delay=True            # só abre quando for escrever; reduz lock sob AV/IO
    )
    fh.setLevel(logging.INFO)
    fh.setFormatter(formatter)
    fh.addFilter(ctx_filter)

    # Fila e listener para escrita em arquivo (thread única, mais robusta)
    q = Queue(-1)
    qh = QueueHandler(q)
    qh.setLevel(logging.INFO)
    qh.addFilter(ctx_filter)

    # Ordem importa: console primeiro, depois queue para arquivo
    logger.addHandler(ch)
    logger.addHandler(qh)

    listener = QueueListener(q, fh, respect_handler_level=True)
    listener.start()

    return logger, listener