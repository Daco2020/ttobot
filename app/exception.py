class BotException(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(self.message)


class ClientException(Exception):
    def __init__(self, message: str) -> None:
        self.message = message
        super().__init__(self.message)


class UnreadableUrlException(ClientException):
    """서버는 글을 읽지 못했지만, 사람이 열면 정상일 수 있는 링크 (403·404)."""

    def __init__(self, status_code: int) -> None:
        self.status_code = status_code
        super().__init__(f"또봇이 글을 열어보지 못했어요. 상태 코드 : {status_code}")
