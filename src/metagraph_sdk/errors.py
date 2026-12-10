class MetagraphError(Exception):
    """Base exception for SDK failures."""


class APIError(MetagraphError):
    def __init__(self, status: int, method: str, path: str):
        self.status = status
        super().__init__(f"{method} {path}: HTTP {status}")


class NotFound(APIError):
    pass


class Conflict(APIError):
    """Refresh the data and request a new decision before writing."""


class ContractError(MetagraphError):
    """The server response does not conform to the expected DTO."""


class Unavailable(MetagraphError):
    pass


class CircuitOpen(Unavailable):
    pass
