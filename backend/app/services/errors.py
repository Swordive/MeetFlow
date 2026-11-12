class ServiceError(Exception):
    """Business-rule failure carrying the HTTP status it should map to."""

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
