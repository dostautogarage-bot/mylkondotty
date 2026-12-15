class ServiceError(Exception):
    """A business-rule violation that is safe to show to the user."""

    def __init__(self, message, code=None):
        super().__init__(message)
        self.message = message
        self.code = code
