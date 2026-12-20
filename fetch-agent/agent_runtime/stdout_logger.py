"""CLI-only stdout logger for --debug."""


class StdoutLogger:
    def info(self, message: str) -> None:
        print(message)

    def debug(self, message: str) -> None:
        print(message)
